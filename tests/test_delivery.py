"""Real outbound delivery observed at a local SMTP sink and a local signed-webhook receiver.

No mocks: a real socket SMTP server and a real HTTP server are started on high ports, the product
is pointed at them through environment settings only, a product-held notice is queued through the
public route, and the dispatcher delivers it over the network.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import socket
import socketserver
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class _SmtpHandler(socketserver.BaseRequestHandler):
    def handle(self) -> None:
        self.request.settimeout(10)
        stream = self.request.makefile("rwb", buffering=0)
        stream.write(b"220 localhost ESMTP\r\n")

        def send(line: str) -> None:
            stream.write((line + "\r\n").encode("ascii"))

        try:
            while True:
                raw = stream.readline()
                if not raw:
                    break
                command = raw.decode("utf-8", "replace").strip()
                upper = command.upper()
                if upper.startswith("EHLO") or upper.startswith("HELO"):
                    # No STARTTLS and no AUTH are advertised: plain local submission like a relay on loopback.
                    stream.write(b"250-localhost\r\n250 OK\r\n")
                elif upper.startswith("MAIL FROM") or upper.startswith("RCPT TO") or upper.startswith("RSET") \
                        or upper.startswith("NOOP"):
                    send("250 OK")
                elif upper.startswith("DATA"):
                    send("354 End data with <CR><LF>.<CR><LF>")
                    chunks: list[bytes] = []
                    while True:
                        line = stream.readline()
                        if not line:
                            break
                        if line in (b".\r\n", b".\n"):
                            break
                        if line.startswith(b".."):
                            line = line[1:]
                        chunks.append(line)
                    message = b"".join(chunks)
                    self.server.messages.append(message)
                    send("250 OK queued")
                elif upper.startswith("QUIT"):
                    send("221 Bye")
                    break
                else:
                    send("250 OK")
        except OSError:
            pass
        finally:
            try:
                stream.close()
            except OSError:
                pass


class _SmtpServer(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(self) -> None:
        super().__init__(("127.0.0.1", 0), _SmtpHandler)
        self.messages: list[bytes] = []
        self.port = self.server_address[1]


class _WebhookHandler(BaseHTTPRequestHandler):
    def log_message(self, fmt: str, *args) -> None:  # silence test output
        return

    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length) if length else b""
        record = {
            "path": self.path,
            "headers": {key.lower(): value for key, value in self.headers.items()},
            "body": body,
        }
        self.server.records.append(record)
        payload = b'{"received":true}'
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)


class _WebhookServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self) -> None:
        super().__init__(("127.0.0.1", 0), _WebhookHandler)
        self.records: list[dict] = []
        self.port = self.server_address[1]


def _wait_for(predicate, timeout: float = 15.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if predicate():
            return True
        time.sleep(0.1)
    return bool(predicate())


def test_real_outbound_notification_observed_at_smtp_sink_and_signed_webhook(world, client, monkeypatch):
    from app import config

    smtp = _SmtpServer()
    webhook = _WebhookServer()
    smtp_thread = threading.Thread(target=smtp.serve_forever, daemon=True)
    webhook_thread = threading.Thread(target=webhook.serve_forever, daemon=True)
    smtp_thread.start()
    webhook_thread.start()
    secret = "whsec-" + uuid.uuid4().hex
    try:
        # Settings come from the environment only.
        monkeypatch.setenv("SMTP_URL", f"smtp://127.0.0.1:{smtp.port}")
        monkeypatch.setenv("NOTIFY_WEBHOOK_URL", f"http://127.0.0.1:{webhook.port}/hook")
        monkeypatch.setenv("NOTIFY_WEBHOOK_SECRET", secret)
        monkeypatch.delenv("EMAIL_PROVIDER", raising=False)
        config.reset_settings()

        contractor_email = world.users["contractor"]["email"]
        contractor_id = world.users["contractor"]["user_id"]
        headers_admin = world.auth("admin")
        headers_contractor = world.auth("contractor")

        # The route answers at once, after storing the notice; delivery happens outside the request.
        subject = f"SMTP delivery {uuid.uuid4().hex[:8]}"
        message_text = f"Pour permit is in the site office ({uuid.uuid4().hex[:6]})."
        queued = client.post("/api/notifications/notify", headers=headers_admin, json={
            "recipient_user_id": contractor_id, "kind": "inspection_request",
            "subject": subject, "message": message_text})
        assert queued.status_code == 200
        queued_body = queued.json()
        assert queued_body["notice_id"] and queued_body["created_at"]
        assert queued_body["delivery_state"] in ("pending", "outbox")

        # The dispatcher really delivers it to the local SMTP server we started.
        assert _wait_for(lambda: any(subject.encode() in raw for raw in smtp.messages)), \
            f"no SMTP message with subject {subject!r} observed; got {len(smtp.messages)} messages"
        delivered_raw = [raw for raw in smtp.messages if subject.encode() in raw][0]
        delivered_text = delivered_raw.decode("utf-8", "replace")
        assert f"To: {contractor_email}" in delivered_text
        assert "Subject: " + subject in delivered_text
        assert "Pour permit is in the site office" in delivered_text
        assert "X-Cerebrum-Delivery-Id" in delivered_text

        def notice_state() -> str:
            inbox = client.get("/api/notifications", headers=headers_contractor).json()["notices"]
            row = [n for n in inbox if n["notice_id"] == queued_body["notice_id"]][0]
            return row.get("delivery_state") or row.get("status") or ""

        assert _wait_for(lambda: notice_state() == "sent"), f"notice state stayed {notice_state()!r}"
        assert len([raw for raw in smtp.messages if subject.encode() in raw]) == 1  # delivered once

        # Now the signed webhook channel: with no SMTP_URL, the notice goes out as an HMAC-signed POST.
        monkeypatch.delenv("SMTP_URL", raising=False)
        config.reset_settings()
        subject_hook = f"Webhook delivery {uuid.uuid4().hex[:8]}"
        message_hook = f"Repair ready to verify ({uuid.uuid4().hex[:6]})."
        queued_hook = client.post("/api/notifications/notify", headers=headers_admin, json={
            "recipient_user_id": contractor_id, "kind": "ncr_action",
            "subject": subject_hook, "message": message_hook})
        assert queued_hook.status_code == 200

        assert _wait_for(lambda: any(subject_hook.encode() in record["body"] for record in webhook.records)), \
            "no signed webhook POST was observed at the local HTTP receiver"
        received = [record for record in webhook.records if subject_hook.encode() in record["body"]][0]
        body = received["body"]
        expected_sig = "sha256=" + hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
        assert received["headers"].get("x-cerebrum-signature") == expected_sig
        assert received["headers"].get("content-type", "").startswith("application/json")
        assert received["path"] == "/hook"
        envelope = json.loads(body.decode("utf-8"))
        assert envelope.get("subject") == subject_hook or subject_hook in json.dumps(envelope)
        assert message_hook in json.dumps(envelope)
        assert received["headers"].get("x-cerebrum-delivery-id")

        hook_notice_id = queued_hook.json()["notice_id"]
        assert _wait_for(lambda: any(
            n["notice_id"] == hook_notice_id and (n.get("delivery_state") or n.get("status")) == "sent"
            for n in client.get("/api/notifications", headers=headers_contractor).json()["notices"]))

        # Sending the same request again with the same idempotency key queues the same notice once:
        # one stored notice, one outbound message, never sent twice.
        idem = f"notify-{uuid.uuid4().hex}"
        subject_once = f"Once only {uuid.uuid4().hex[:8]}"
        payload_once = {"recipient_user_id": contractor_id, "kind": "system", "subject": subject_once,
                        "message": "One message only.", "idempotency_key": idem}
        first = client.post("/api/notifications/notify", headers=headers_admin, json=payload_once)
        second = client.post("/api/notifications/notify", headers=headers_admin, json=payload_once)
        assert first.status_code == 200 and second.status_code == 200
        assert first.json()["notice_id"] == second.json()["notice_id"]
        assert _wait_for(lambda: any(subject_once.encode() in record["body"] for record in webhook.records))
        # Give a moment for any duplicate to appear, then count.
        time.sleep(0.8)
        matching = [record for record in webhook.records if subject_once.encode() in record["body"]]
        assert len(matching) == 1, f"the notice was delivered {len(matching)} times"
    finally:
        for name in ("SMTP_URL", "NOTIFY_WEBHOOK_URL", "NOTIFY_WEBHOOK_SECRET"):
            monkeypatch.delenv(name, raising=False)
        os.environ.pop("NOTIFY_WEBHOOK_ALLOW_PRIVATE", None)
        config.reset_settings()
        try:
            smtp.shutdown()
            smtp.server_close()
        except Exception:
            pass
        try:
            webhook.shutdown()
            webhook.server_close()
        except Exception:
            pass
