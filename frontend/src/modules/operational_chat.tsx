/* Operational chat: ask the uploaded price list / procedures file.
 *
 * Every answer is extractive and cited: the handler returns the matching
 * lines with the source document id and line range, and the authority label
 * of the layer they came from. Uploading a file stores it content-addressed
 * (document_upload_and_price_list); nothing is seeded. The chat also lists
 * today's bookings so the operator can talk about a real job while asking. */
import { useEffect, useState } from "react";
import { Json, call, create, list } from "../api";

const MODULE_ID = "operational_chat";
const PRODUCT_ID = "product";

type Message = {
  role: "operator" | "assistant";
  text: string;
  sources: Json[];
  authority?: string;
};

export default function OperationalChatModule() {
  const [messages, setMessages] = useState<Message[]>([]);
  const [question, setQuestion] = useState<string>("");
  const [filename, setFilename] = useState<string>("price-list.txt");
  const [content, setContent] = useState<string>("");
  const [indexed, setIndexed] = useState<number>(0);
  const [bookings, setBookings] = useState<Json[]>([]);
  const [busy, setBusy] = useState<boolean>(false);

  useEffect(() => {
    void (async () => {
      const answer = await list("booking_management");
      setBookings(Array.isArray(answer.body.items) ? answer.body.items : []);
    })();
  }, []);

  async function upload() {
    if (!content.trim()) {
      setMessages([
        ...messages,
        { role: "assistant", text: "Paste the price list or procedures text first.", sources: [] },
      ]);
      return;
    }
    setBusy(true);
    const answer = await create("document_upload_and_price_list", {
      filename,
      content_type: "text/plain",
      content,
    });
    setBusy(false);
    if (answer.status !== 200 || answer.body.ok === false) {
      setMessages([
        ...messages,
        { role: "assistant", text: "upload refused: " + JSON.stringify(answer.body).slice(0, 240), sources: [] },
      ]);
      return;
    }
    setIndexed(Number(answer.body.chunks || 0));
    setMessages([
      ...messages,
      {
        role: "assistant",
        text:
          "Indexed " +
          String(answer.body.filename || filename) +
          " as " +
          String(answer.body.document_id || "").slice(0, 12) +
          "… (" +
          String(answer.body.chunks || 0) +
          " chunks).",
        sources: [],
      },
    ]);
  }

  async function ask() {
    const text = question.trim();
    if (!text) return;
    setBusy(true);
    const answer = await create("document_upload_and_price_list", { question: text });
    setBusy(false);
    const body = answer.body || {};
    const grounded = body.answer || {};
    const sources = Array.isArray(grounded.sources) ? grounded.sources : [];
    const lines = grounded.answer
      ? String(grounded.answer)
      : String(grounded.reason || body.error || "no answer");
    setMessages([
      ...messages,
      { role: "operator", text, sources: [] },
      {
        role: "assistant",
        text: lines,
        sources,
        authority: grounded.authority ? String(grounded.authority) : undefined,
      },
    ]);
    setQuestion("");
  }

  return (
    <section data-module={MODULE_ID} data-product={PRODUCT_ID}>
      <header>
        <h2>Ask the price list</h2>
        <p>
          Answers cite the document and the line range they came from. The index is
          empty until you upload a price list, service menu or procedures file.
        </p>
      </header>

      <div data-panel="upload">
        <input
          aria-label="document filename"
          value={filename}
          onChange={(event) => setFilename(event.target.value)}
        />
        <textarea
          aria-label="document text"
          rows={4}
          value={content}
          onChange={(event) => setContent(event.target.value)}
          placeholder="Paste the price list / procedures text"
        />
        <button type="button" onClick={() => void upload()} disabled={busy}>
          Upload document
        </button>
        <span className="dim">{indexed} chunks indexed</span>
      </div>

      <div data-panel="transcript">
        {messages.length === 0 && <p>No conversation yet.</p>}
        <ol>
          {messages.map((message, index) => (
            <li key={index} data-role={message.role}>
              <strong>{message.role === "operator" ? "You" : "Assistant"}:</strong>{" "}
              <span>{message.text}</span>
              {message.authority && (
                <em data-authority={message.authority}> [{message.authority}]</em>
              )}
              {message.sources.length > 0 && (
                <ul>
                  {message.sources.map((source, position) => (
                    <li key={position} data-source={String(source.document_id)}>
                      {String(source.filename || source.document_id)} lines{" "}
                      {String(source.line_start)}–{String(source.line_end)}
                    </li>
                  ))}
                </ul>
              )}
            </li>
          ))}
        </ol>
      </div>

      <div data-panel="compose">
        <input
          aria-label="question"
          size={52}
          value={question}
          placeholder="e.g. how much is a three-room steam clean?"
          onChange={(event) => setQuestion(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === "Enter") void ask();
          }}
        />
        <button type="button" onClick={() => void ask()} disabled={busy}>
          Ask
        </button>
      </div>

      <p className="dim">
        Bookings on file: {bookings.length}. Recently requested:{" "}
        {bookings
          .slice(-3)
          .map((booking) => String(booking.service || booking.id))
          .join(", ") || "none"}
        .
      </p>
    </section>
  );
}
