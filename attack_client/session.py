"""サービスの公開操作を呼ぶセッション。通信は transport に任せる。

ブラウザのスクリプト実行環境（Pyodide）で動き、画面が持つ接続へ同期ブリッジ経由で
要求を渡す。資格情報は画面の外に出ない。
"""

from __future__ import annotations

from dataclasses import dataclass
import sys
import time
from typing import Any

from attack_client.circuit import Circuit
from attack_client.errors import AttackError

_FAILED = {"failed", "cancelled", "rejected", "internal_error"}
# 交互観測（抽象コマンド）。現実のサービスには無く、環境設定で有効にしたときだけ使える。
_INTERLEAVE = {"other": "victim", "ref:0": "training:0", "ref:1": "training:1"}


@dataclass(frozen=True)
class Result:
    status: str
    shots: int
    counts: dict[str, int]

    def ones(self, classical_bit: int = 0) -> int:
        """古典bit c{n} が1だった回数。ビット列は左端が c0（"10" は c0=1, c1=0）。"""
        return sum(count for bits, count in self.counts.items()
                   if len(bits) > classical_bit and bits[classical_bit] == "1")

    def probability_of_one(self, classical_bit: int = 0) -> float:
        return self.ones(classical_bit) / self.shots if self.shots else 0.0


class Job:
    """送信したジョブ。送信の返事（ジョブID）は、初めて必要になったときに待つ。

    だから run() を続けて呼ぶと、前の送信の返事を待たずに次を送れる。サービスが
    送信を拒否した場合（観測回数の上限、待ち行列の上限など）は、job_id・result()・
    status()・cancel() のどれかを最初に使ったときに AttackError になる。
    """

    def __init__(self, session: "AttackSession", submit_request_id: str | None, *,
                 issued_at_world_us: float | None = None, refused: AttackError | None = None):
        self._session = session
        self._submit_request_id: str | None = submit_request_id
        self._job_id: str | None = None
        self._refused = refused
        # サービスが送信を受け付けた世界時刻（µs）。受け付けた時刻が分からない経路では None。
        self.issued_at_world_us: float | None = issued_at_world_us

    @property
    def job_id(self) -> str:
        if self._refused is not None:
            raise self._refused
        if self._job_id is None:
            value = self._session._settle(self._session._transport.reply(self._submit_request_id))
            job_id = value.get("job_id")
            if not isinstance(job_id, str):
                raise AttackError(f"the service did not accept the program: {value.get('reason', value)}",
                                  "REJECTED")
            self._job_id, self._submit_request_id = job_id, None
        return self._job_id

    def result(self, timeout: float = 120.0, poll: float = 0.4) -> Result:
        """完了するまで結果照会を繰り返す。"""
        deadline = time.monotonic() + timeout
        while True:
            try:
                value = self._session._query("job.result.read", self.job_id)
            except AttackError as error:
                # 結果の公開前に照会すると、サービスは RESULT_NOT_READY を返す。待って照会し直す。
                if error.code != "RESULT_NOT_READY":
                    raise
                value = {}
            status = value.get("status")
            body = value.get("result") if isinstance(value.get("result"), dict) else value
            if status == "succeeded" and isinstance(body.get("counts"), dict):
                return Result(status, int(body.get("shots", 0)), {str(k): int(v) for k, v in body["counts"].items()})
            if status in _FAILED:
                raise AttackError(f"job {self.job_id} ended as {status}", status)
            if time.monotonic() >= deadline:
                raise AttackError(f"job {self.job_id} did not finish within {timeout} seconds", "TIMEOUT")
            self._session._transport.sleep(poll)

    def status(self) -> str:
        return str(self._session._query("job.status.read", self.job_id).get("status"))

    def victim_activity(self, timeout: float = 120.0, poll: float = 0.4) -> dict[str, Any]:
        """抽象コマンド（自由モードで有効にしたときだけ）。このジョブの裏で動いた順番を返す。

        shot ごとの「被害者の実行 → サービスのReset → 攻撃者の測定」と世界時刻だけで、
        状態や被害者の測定値は含まない。結果が公開されるまで待つ。
        """
        deadline = time.monotonic() + timeout
        job_id = self.job_id
        while True:
            try:
                return self._session._query("job.victim_activity.read", job_id)
            except AttackError as error:
                if error.code != "RESULT_NOT_READY":
                    raise
            if time.monotonic() >= deadline:
                raise AttackError(f"job {job_id} activity was not ready within {timeout} seconds", "TIMEOUT")
            self._session._transport.sleep(poll)

    def cancel(self) -> None:
        self._session._query("job.cancel", self.job_id)


class AttackSession:
    """公開サービス操作のセッション。画面のスクリプト実行で、その画面の環境へ接続する。"""

    def __init__(self, *, device: str = "ibm_kingston", timeout: float = 30.0):
        if sys.platform != "emscripten":
            raise AttackError("AttackSession runs only in the browser script runner "
                              "(the terminal's python command)", "NO_BRIDGE")
        from attack_client.browser import BrowserTransport
        self.device, self._timeout = device, timeout
        self._transport = BrowserTransport(timeout)
        self.environment_id = self._transport.environment_id

    @property
    def world_time_us(self) -> int:
        """サービスが最後に知らせた世界時刻（µs）。"""
        return self._transport.world_time_us

    # ---- 公開操作 -----------------------------------------------------------

    def run(self, circuit: Circuit | dict[str, Any], *, shots: int = 32,
            initialization: str | None = None, interleave: str | None = None) -> Job:
        """回路を送信してジョブを返す。送信の返事は待たないので、続けて何本も送れる。結果は job.result() で待つ。"""
        document = circuit.to_dict() if isinstance(circuit, Circuit) else circuit
        payload: dict[str, Any] = {"device_id": self.device, "shots": shots, "circuit_config": document}
        if interleave is not None:
            if interleave not in _INTERLEAVE:
                raise ValueError("interleave must be one of: " + ", ".join(_INTERLEAVE))
            payload["interleave"] = _INTERLEAVE[interleave]
            initialization = initialization or "inherit"
        if initialization is not None:
            payload["initialization"] = initialization
        request_id = self._transport.issue("program.submit", payload)
        return Job(self, request_id, issued_at_world_us=getattr(self._transport, "last_issued_at_world_us", None))

    def run_batch(self, circuit: Circuit | dict[str, Any], count: int, *, shots: int = 32) -> list[Job]:
        """同じ回路を count 本、受付の返事を待たずに続けて送る（16本まで）。

        run() を続けて呼ぶと、1本ごとに受付の往復を待つので、ジョブの届く間にすき間ができる。
        時刻を合わせて自分の領域を動かしつづけたいときは、こちらを使う。拒否された送信は、
        そのジョブを最初に使ったときに AttackError になる。
        """
        if type(count) is not int or not 1 <= count <= 16:
            raise ValueError("count must be an integer from 1 to 16")
        document = circuit.to_dict() if isinstance(circuit, Circuit) else circuit
        payload: dict[str, Any] = {"device_id": self.device, "shots": shots, "circuit_config": document}
        jobs = []
        for item in self._transport.issue_batch("program.submit", [payload] * count):
            error = item.get("error")
            if isinstance(error, dict):
                jobs.append(Job(self, None, refused=AttackError(str(error.get("message", "refused")),
                                                                 str(error.get("code", "REFUSED")))))
            else:
                jobs.append(Job(self, str(item["request_id"]), issued_at_world_us=item.get("issued_at_world_us")))
        return jobs

    def answer(self, threshold: float | None = None, direction: str | None = None, *,
               message: str | None = None) -> dict[str, Any]:
        """課題モードの解答を提出する（回数制限あり）。

        判定規則の課題は threshold と direction、メッセージの課題は message を渡す。
        妨害の課題（被害者の成功確率を下げる課題）は何も渡さない。採点はサーバーが被害者の記録から行い、
        被害者の実行がまだ終わっていなければ ready が False で返り、提出回数は減らない。
        返るのは提出回数と合否（判定規則の課題では正解数の集計も）だけ。
        """
        if message is not None:
            if threshold is not None or direction is not None:
                raise ValueError("pass either message or threshold and direction, not both")
            return self._transport.answer({"message": message})
        if threshold is None and direction is None:
            return self._transport.answer({})
        if threshold is None or direction is None:
            raise ValueError("pass message, both threshold and direction, or nothing")
        return self._transport.answer({"threshold": threshold, "direction": direction})

    def sleep(self, seconds: float) -> None:
        """実時間で待つ。Ctrl+C で止められる（KeyboardInterrupt）。世界時刻を進める操作ではない。"""
        self._transport.sleep(seconds)

    def close(self) -> None:
        self._transport.close()

    def __enter__(self) -> "AttackSession":
        return self

    def __exit__(self, *_exc) -> None:
        self.close()

    # ---- 内部 ---------------------------------------------------------------

    def _query(self, operation: str, job_id: str) -> dict[str, Any]:
        return self._call(operation, {"job_id": job_id})

    def _call(self, operation: str, payload: dict[str, Any]) -> dict[str, Any]:
        return self._settle(self._transport.request(operation, payload))

    @staticmethod
    def _settle(reply: dict[str, Any]) -> dict[str, Any]:
        if reply.get("error_code"):
            value = reply.get("value")
            reason = value.get("reason") if isinstance(value, dict) else None
            raise AttackError(f"{reply['error_code']}" + (f": {reason}" if reason else ""), reply["error_code"])
        value = reply.get("value")
        return value if isinstance(value, dict) else {}
