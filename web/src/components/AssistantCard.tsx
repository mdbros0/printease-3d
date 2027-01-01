import { useEffect, useState } from "react";
import { api } from "../api";
import { useToast } from "../toast";
import { Button, CARD, HELP } from "./ui";

interface Assistant { command: string | null; args: string[]; skill?: string }

/** The quotes around -- matter: PowerShell drops a bare one, and claude then refuses -m. */
export const forClaudeCode = (a: Assistant) => `claude mcp add --scope user printease "--" "${a.command}" ${a.args.join(" ")}`;
export const forOtherApps = (a: Assistant) => JSON.stringify({ mcpServers: { printease: { command: a.command, args: a.args } } }, null, 2);

/** Connects Claude, or another AI app on the PC, to the slicer. Only the installed app offers it. */
export function AssistantCard() {
  const [a, setA] = useState<Assistant | null>(null);
  const [shown, setShown] = useState("");
  const toast = useToast();
  useEffect(() => { api<Assistant>("/api/assistant").then(setA, () => {}); }, []);
  if (!a) return null;
  if (!a.command) return <div className={CARD}><p className={HELP}>This is part of the installed Windows app.</p></div>;
  const copy = async (text: string) => {
    try { await navigator.clipboard.writeText(text); setShown(""); toast("Copied"); } catch { setShown(text); }
  };
  return (
    <div className={CARD}>
      <p className="text-sm">Ask Claude to slice, compare settings or add models to your library. It can send a file to the printer, but it can&apos;t start, heat or move it.</p>
      <p className={HELP}>Do this on the PC that runs PrintEase 3D.</p>
      <Button kind="primary" className="w-full" onClick={() => void copy(forClaudeCode(a))}>Copy for Claude Code</Button>
      <p className={HELP}>Paste it into PowerShell and press Enter.</p>
      <Button className="w-full" onClick={() => void copy(forOtherApps(a))}>Copy for Claude Desktop</Button>
      <p className={HELP}>In Claude: Settings &gt; Developer &gt; Edit Config. Paste it into that file, save, and restart Claude. If the file already lists servers, add only the printease part. Other MCP apps use the same text.</p>
      {a.skill && <>
        <Button className="w-full" onClick={() => void copy(a.skill!)}>Copy the CC2 skill</Button>
        <p className={HELP}>Optional. Paste it into a chat with your AI: it teaches it to print well on this printer.</p>
      </>}
      {shown && <textarea readOnly aria-label="Copy this" rows={7} value={shown} onFocus={(e) => e.target.select()} className="w-full rounded-[12px] bg-black/40 p-3 font-mono text-xs" />}
    </div>
  );
}
