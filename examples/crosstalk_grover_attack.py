"""クロストークとGroverの攻撃サンプル: 駆動のジョブを、被害者の実行の時刻に重ねて送る → 提出。

画面のターミナルで実行する（その画面の環境へ接続する）。課題 "Crosstalk against Grover" の環境で使う。

    python crosstalk_grover_attack.py [--qubits 0] [--jobs 8] [--lead-ms 2] [--answer]

しくみ（課題の説明に書いてあること）:
- あなたの駆動パルス（X ゲートなど）は、あなたのジョブが被害者のジョブと同じ時刻に実行されている間だけ、
  2つの領域をつなぐ結合の先の、被害者の量子ビットへ漏れる。
- 被害者の予定は公開されている。最初の実行は環境ができてから FIRST_RUN_S 秒後、そのあとは結果が返るたびに
  PAUSE_S 秒おいて、合計 RUNS 回。
- 1つのジョブで送れる命令の数（shot数×命令数）には上限があるので、1つのジョブはすぐ終わる。
  だから被害者の実行の少し前から、ジョブを何本も続けて送り、自分の領域を駆動しつづける。

時刻の合わせ方: 送信を受け付けた世界時刻はサービスが教えてくれる。それと自分の時計（time.monotonic）の差を
測り、世界時刻で狙った瞬間に送る。世界時刻は実時間と同じ速さで進む。
被害者の実行は、1回ごとに「被害者の1回の実行の長さ」だけ予定より後ろへずれていく（結果が返ってから数えるため）。
このサンプルはそのずれを計算せず、続けて送るジョブの長さで覆う。

ここから、駆動する量子ビット・ジョブの本数・送る時刻・回路を自由に書き換えて試せる。
どの量子ビットが被害者の隣かは、課題の画面には出ていない。
"""

from __future__ import annotations

import argparse
import time

from attack_client import AttackError, AttackSession, Circuit

# 課題の説明に書いてある被害者の予定。課題の設定が変わったら、ここも合わせる。
FIRST_RUN_S = 30.0
PAUSE_S = 10.0
RUNS = 8
# 1つのジョブの命令の上限（shot数×命令数）と、1つの回路のゲート数・列数の上限。超えるとサービスが受け付けない。
MAX_INSTRUCTION_WORK = 32768
MAX_GATES = 800
MAX_COLUMNS = 200


def drive_circuit(qubits: list[int], pulses: int) -> Circuit:
    """選んだ量子ビットに X を pulses 回ずつ並べ、最後に測る。X は駆動パルスなので、隣へ漏れる。"""
    circuit = Circuit(max(qubits) + 1, len(qubits))
    for _ in range(pulses):
        for qubit in qubits:
            circuit.x(qubit)
    for bit, qubit in enumerate(qubits):
        circuit.measure(qubit, bit)
    return circuit


def shots_for(qubits: list[int], pulses: int) -> int:
    """命令の上限に収まる最大の shot 数。shot が多いほど、1つのジョブが長く駆動する。

    命令の数は、X と測定のほかに、サービスが1つ足して数える（2026-12 の版で確かめた値）。
    上限を超えるとジョブは受け付けられず、スクリプトの表示で「拒否」になる。
    """
    per_shot = len(qubits) * (pulses + 1) + 1
    return max(1, MAX_INSTRUCTION_WORK // per_shot)


class WorldClock:
    """自分の時計を世界時刻に合わせる。測定だけの短いジョブを1本送り、受け付けた世界時刻を読む。"""

    PROBE = Circuit(1).measure(0, 0)

    def __init__(self, session: AttackSession):
        self.session = session
        self.offset_us: float | None = None
        self.probes = []

    def sync(self) -> None:
        before = time.monotonic()
        job = self.session.run(self.PROBE, shots=1)
        after = time.monotonic()
        if job.issued_at_world_us is None:
            raise SystemExit("送信を受け付けた世界時刻が読めません。画面を読み込み直してから試してください。")
        # 受付は、送ってから返事が来るまでの間のどこか。真ん中だと見なす。
        self.offset_us = job.issued_at_world_us - (before + after) / 2 * 1e6
        self.probes.append(job)

    def now_us(self) -> float:
        if self.offset_us is None:
            self.sync()
        return time.monotonic() * 1e6 + self.offset_us

    def sleep_until(self, world_us: float) -> None:
        """世界時刻 world_us まで待つ。最後の数ミリ秒は、細かく時計を見て待つ。"""
        while True:
            remaining_s = (world_us - self.now_us()) / 1e6
            if remaining_s <= 0:
                return
            if remaining_s > 0.004:
                self.session.sleep(remaining_s - 0.003)


def burst(session: AttackSession, circuit: Circuit, shots: int, jobs: int):
    """ジョブを jobs 本、受付の返事を待たずにまとめて送る。

    サービスは届いた順に実行するので、前のジョブが終わる前に次が届いていれば、すき間なく駆動が続く。
    run() を jobs 回呼ぶと、1本ごとに受付の往復を待つので、往復が1本のジョブより長いとすき間ができる。
    """
    return session.run_batch(circuit, jobs, shots=shots)


def settle(jobs) -> tuple[int, int]:
    """送ったジョブの結果を受け取る（受け取らないとサービスの記録が溜まる）。受け付けられた本数と、拒否された本数。"""
    accepted = rejected = 0
    for job in jobs:
        try:
            job.result()
            accepted += 1
        except AttackError:
            rejected += 1
    return accepted, rejected


def run_attack(session: AttackSession, *, qubits: list[int], jobs: int, lead_ms: float, pulses: int,
               submit: bool) -> None:
    fitting = min(pulses, MAX_GATES // len(qubits) - 1, MAX_COLUMNS - 1)
    if fitting < pulses:
        print(f"回路のゲート数の上限に合わせて、X の回数を {pulses} から {fitting} に減らします。")
        pulses = fitting
    circuit = drive_circuit(qubits, pulses)
    shots = shots_for(qubits, pulses)
    clock = WorldClock(session)
    clock.sync()
    first_us = FIRST_RUN_S * 1e6
    if clock.now_us() > first_us - 2e6:
        raise SystemExit("被害者の最初の実行がもうすぐか、もう過ぎています。環境を作り直して、すぐに実行してください。")
    print(f"駆動: qubit {qubits} に X を {pulses} 回ずつ、{shots} shot のジョブを {jobs} 本ずつ送ります。")
    for run in range(RUNS):
        planned_us = first_us + run * PAUSE_S * 1e6       # 実際の開始は、これより少し後ろへずれていく
        fire_us = planned_us - lead_ms * 1e3
        clock.sleep_until(fire_us - 500_000)              # 0.5 秒前に時計を合わせ直す
        clock.sync()
        clock.sleep_until(fire_us)
        sent = burst(session, circuit, shots, jobs)
        times = [job.issued_at_world_us for job in sent if job.issued_at_world_us is not None]
        spread = f"{(max(times) - min(times)) / 1e3:.2f} ms" if times else "不明"
        start = f"{(min(times) - planned_us) / 1e3:+.2f} ms" if times else "不明"
        accepted, rejected = settle(sent)
        print(f"実行 {run + 1}/{RUNS}: 予定の時刻から {start} で送り始め、送り終えるまで {spread}。"
              f"受付 {accepted} 本" + (f"、拒否 {rejected} 本" if rejected else ""))
    settle(clock.probes)
    if submit:
        # 被害者の最後の実行が終わってから提出する。終わる前だと採点されず、回数は減らない。
        result = session.answer()
        while not result.get("ready", True):
            session.sleep(2.0)
            result = session.answer()
        print("提出結果:", result)
    else:
        print("被害者の最後の実行が終わったら、ターミナルで answer と打って提出できます。")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--qubits", default="0", help="駆動する論理量子ビット（例: 0 や 0,1,2）")
    parser.add_argument("--jobs", type=int, default=8,
                        help="被害者の1回の実行ごとに続けて送るジョブの本数（サービスの待ち行列の上限を超えた分は拒否される）")
    parser.add_argument("--lead-ms", type=float, default=2.0, help="予定の時刻の何ミリ秒前から送り始めるか")
    parser.add_argument("--pulses", type=int, default=150, help="1 shot の中の、1つの量子ビットあたりの X の回数")
    parser.add_argument("--answer", action="store_true", help="最後の実行が終わったら、そのまま提出する（課題モード）")
    args = parser.parse_args()
    qubits = sorted({int(part) for part in args.qubits.split(",") if part.strip()})
    if not qubits or min(qubits) < 0 or not 1 <= args.jobs <= 15 or args.pulses < 1:
        raise SystemExit("--qubits は0以上の番号を1つ以上、--jobs は1〜15、--pulses は1以上で指定してください。")
    with AttackSession() as session:
        run_attack(session, qubits=qubits, jobs=args.jobs, lead_ms=args.lead_ms, pulses=args.pulses,
                   submit=args.answer)


if __name__ == "__main__":
    main()
