/* UI module: operational_chat — ask the education document surface. */
import { useCallback, useState } from "react";

const MODULE_ID = "operational_chat";
const PRODUCT_ID = "education";

const token = () => window.localStorage.getItem("platform-token") || "";
const auth = () => ({ Authorization: "Bearer " + token(), "Content-Type": "application/json" });

export default function OperationalChatModule() {
  const [question, setQuestion] = useState<string>("");
  const [answer, setAnswer] = useState<string>("");
  const [busy, setBusy] = useState<boolean>(false);

  const ask = useCallback(async () => {
    setBusy(true);
    try {
      const res = await fetch("/v1/education_v2", {
        method: "POST",
        headers: auth(),
        body: JSON.stringify({
          title: "operator question",
          text: question,
          document_type: "cohort-question",
          status: "draft",
        }),
      });
      const body = await res.json().catch(() => ({}));
      setAnswer(
        body.ok
          ? JSON.stringify(body.result ?? body, null, 2)
          : "HTTP " + res.status + ": " + (body.error || "refused"),
      );
    } catch (err) {
      setAnswer("unreachable: " + String(err));
    } finally {
      setBusy(false);
    }
  }, [question]);

  return (
    <section data-module={MODULE_ID} data-product={PRODUCT_ID}>
      <header>
        <h2>Ask the program documents</h2>
        <p className="dim">Answers carry the authority layer they came from.</p>
      </header>
      <label htmlFor="chat-question">Question</label>
      <textarea
        id="chat-question"
        rows={4}
        value={question}
        onChange={(event) => setQuestion(event.target.value)}
      />
      <button type="button" id="chat-ask" disabled={busy || !question.trim()} onClick={ask}>
        {busy ? "Asking…" : "Ask"}
      </button>
      <pre id="chat-answer">{answer}</pre>
    </section>
  );
}
