"""Controlling-terminal human confirmation.

The gateway never reads consent from the environment, piped stdin or a stored value.
Tests inject the read/write seam; production requires an interactive controlling TTY.
"""

from __future__ import annotations

import os
import secrets
from collections.abc import Callable

from knot_base.domain.changes import ReviewDecision, ReviewRequest
from knot_base.domain.results import Result, err, ok
from knot_base.domain.review_projection import ReviewProjection
from knot_base.domain.reviews import ReviewConfirmation


def _sanitize(value: str) -> str:
    return "".join(character if character.isprintable() or character in {"\n", "\t"} else "?" for character in value)


class TerminalReviewGateway:
    def __init__(
        self,
        *,
        read_line: Callable[[], str] | None = None,
        write: Callable[[str], None] | None = None,
    ) -> None:
        self._read_line = read_line
        self._write = write

    def _emit(self, text: str) -> None:
        if self._write is not None:
            self._write(text)
            return
        os.write(2, _sanitize(text).encode("utf-8", errors="replace"))

    def _read(self) -> str | None:
        if self._read_line is not None:
            return self._read_line()
        try:
            descriptor = os.open("/dev/tty", os.O_RDONLY | os.O_CLOEXEC)
        except OSError:
            return None
        try:
            chunks = bytearray()
            while len(chunks) < 4096:
                chunk = os.read(descriptor, 1)
                if not chunk or chunk in {b"\n", b"\r"}:
                    break
                chunks.extend(chunk)
            return chunks.decode("utf-8", errors="replace")
        except OSError:
            return None
        finally:
            os.close(descriptor)

    def confirm(
        self,
        projection: ReviewProjection,
        *,
        mode: str = "approve",
        acknowledgement_tokens: tuple[str, ...] | None = None,
    ) -> Result[ReviewConfirmation]:
        challenge = secrets.token_hex(12)
        tokens = acknowledgement_tokens if acknowledgement_tokens is not None else projection.acknowledgements
        self._emit(
            _sanitize(
                "\n".join(
                    (
                        f"Knot Base {mode} review",
                        f"proposal: {projection.proposal_id}",
                        f"revision: {projection.revision_number}",
                        f"digest: {projection.review_digest.value}",
                        f"projection: {projection.projection_digest.value}",
                        f"origin: {projection.origin_kind} {projection.origin_ref}",
                        f"paths: {len(projection.scope)}",
                        f"challenge: {challenge}",
                        *[f"risk: {risk}" for risk in projection.risks],
                        *[f"acknowledge: {token}" for token in tokens],
                        "",
                    )
                )
            )
        )
        answer = self._read()
        if answer is None or answer.strip() != challenge:
            return err("APPROVAL_REQUIRED")
        accepted: list[str] = []
        for token in tokens:
            self._emit(f"acknowledge {token}? type yes to accept: ")
            response = self._read()
            if response is None or response.strip().lower() != "yes":
                return err("APPROVAL_REQUIRED")
            accepted.append(token)
        self._emit(f"confirm {mode} {challenge}? type yes to continue: ")
        final = self._read()
        if final is None or final.strip().lower() != "yes":
            return err("APPROVAL_REQUIRED")
        reviewer = "local-operator"
        return ok(
            ReviewConfirmation(
                approved=True,
                challenge=challenge,
                acknowledgements=tuple(sorted(accepted)),
                reviewer=reviewer,
            )
        )

    def review(self, request: ReviewRequest) -> Result[ReviewDecision]:
        challenge = secrets.token_hex(12)
        self._emit(
            _sanitize(
                "\n".join(
                    (
                        "Knot Base approval",
                        request.rendered_preview,
                        f"proposal: {request.version.proposal_id}",
                        f"revision: {request.version.revision_number}",
                        f"digest: {request.change_digest.value}",
                        f"scope: {', '.join(request.permission_scope)}",
                        f"challenge: {challenge}",
                        "",
                    )
                )
            )
        )
        answer = self._read()
        if answer is None or answer.strip() != challenge:
            return err("APPROVAL_REQUIRED")
        self._emit("type yes to approve: ")
        final = self._read()
        if final is None or final.strip().lower() != "yes":
            return err("APPROVAL_REQUIRED")
        return ok(
            ReviewDecision(
                approved=True,
                version=request.version,
                change_digest=request.change_digest,
                permission_scope=request.permission_scope,
                checkout=request.checkout,
                session_challenge=challenge,
                reviewer="local-operator",
            )
        )


__all__ = ["TerminalReviewGateway"]
