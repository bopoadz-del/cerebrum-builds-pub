/* Generated UI shell for Construction Commercial Management Platform */
import { useEffect, useState } from "react";
import CommandCenterModule from "./modules/command_center";
import OperationalChatModule from "./modules/operational_chat";
import ResidentEngineerModule from "./modules/resident_engineer";
import { platformToken, rememberToken } from "./modules/api";

const SCREENS: Record<string, { label: string; render: () => any }> = {
  command_center: { label: "Command centre", render: () => <CommandCenterModule /> },
  operational_chat: { label: "Operational chat", render: () => <OperationalChatModule /> },
  resident_engineer: { label: "Resident engineer", render: () => <ResidentEngineerModule /> },
};

function currentScreen(): string {
  const name = (window.location.hash || "").replace(/^#\/?/, "").split("/")[0];
  return name && SCREENS[name] ? name : "command_center";
}

export default function App() {
  const [screen, setScreen] = useState<string>(currentScreen());
  const [token, setToken] = useState<string>(platformToken());

  useEffect(() => {
    const onHash = () => setScreen(currentScreen());
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);

  function connect() {
    rememberToken(token.trim());
    window.location.reload();
  }

  const Active = SCREENS[screen] ? SCREENS[screen].render : SCREENS.command_center.render;

  return (
    <main data-product="construction">
      <h1>Construction Commercial Management Platform</h1>
      <p>
        A commercial-management platform for a single civil-works contract in
        the UAE, billed in AED, operated by a team of five with role-based
        permissions. The QS raises interim payment certificates against
        measured bill-of-quantities lines, certificates flow through review and
        approval to issue, retention and delay damages are calculated from the
        contract's own settings, and the client reviewer signs off.
      </p>

      <div className="row">
        <label htmlFor="platform-token">Bearer token</label>
        <input
          id="platform-token"
          type="password"
          value={token}
          placeholder="platform token"
          onChange={(event) => setToken(event.target.value)}
        />
        <button type="button" onClick={connect}>
          Connect
        </button>
      </div>

      <nav className="row">
        {Object.entries(SCREENS).map(([name, screen]) => (
          <a key={name} href={"#/" + name} data-screen={name}>
            {screen.label}
          </a>
        ))}
      </nav>

      <Active />
    </main>
  );
}
