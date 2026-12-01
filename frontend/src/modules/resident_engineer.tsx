/* UI module: resident_engineer — the program kernel, inspected live. */
import { useCallback, useState } from "react";

const MODULE_ID = "resident_engineer";
const PRODUCT_ID = "education";

const token = () => window.localStorage.getItem("platform-token") || "";
const auth = () => ({ Authorization: "Bearer " + token(), "Content-Type": "application/json" });

type Track = { id: string; name: string; length_weeks: number; weeks: number };

export default function ResidentEngineerModule() {
  const [tracks, setTracks] = useState<Track[]>([]);
  const [status, setStatus] = useState<string>("idle");

  const load = useCallback(async () => {
    setStatus("loading");
    try {
      const res = await fetch("/v1/domain_packs_and_reference_build", {
        method: "POST",
        headers: auth(),
        body: JSON.stringify({ title: "kernel inspection", status: "draft" }),
      });
      const body = await res.json().catch(() => ({}));
      if (body.ok) {
        setTracks(body.result?.tracks ?? []);
        setStatus(
          "packs: " + (body.result?.packs ?? []).join(", ") +
            " · reference lint clean: " + String(body.result?.reference?.lint_clean),
        );
      } else {
        setStatus("HTTP " + res.status + ": " + (body.error || "refused"));
      }
    } catch (err) {
      setStatus("unreachable: " + String(err));
    }
  }, []);

  return (
    <section data-module={MODULE_ID} data-product={PRODUCT_ID}>
      <header>
        <h2>Program kernel</h2>
        <p className="dim">Structure from code, content from the installed track.v1 packs.</p>
      </header>
      <button type="button" id="kernel-load" onClick={load}>
        Load installed tracks
      </button>
      <p id="kernel-status">{status}</p>
      <ul>
        {tracks.map((track) => (
          <li key={track.id} data-track={track.id}>
            {track.name} · {track.length_weeks} weeks · {track.weeks} scheduled
          </li>
        ))}
      </ul>
    </section>
  );
}
