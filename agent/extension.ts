// Pi extension for a caserate run: puts the agent's shell in the sandbox and holds it to its context limit.
import { createBashTool, type ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { existsSync, readFileSync, writeFileSync } from "node:fs";

const { limit, sandbox, answer, status } = JSON.parse(process.env.CASERATE_RUN!);
const STEP = 0.1; // report the remaining context each time this share of the limit is used
const CHARS_PER_TOKEN = 3; // on the low side, so that estimates err towards too many tokens
const RESERVE = Math.min(3000, limit * 0.1); // kept free of command output, for submitting
const MOST = 150_000; // characters of output from one command
const LAST_TURNS = 3; // turns allowed after the limit, for submitting only
const REMINDERS = 2; // times to prompt an agent that stops without submitting

const quote = (s: string) => `'${s.replaceAll("'", `'\\''`)}'`;
const n = (x: number) => (Math.round(x / 100) * 100).toLocaleString("en-US");

export default function (pi: ExtensionAPI) {
  let used = 0; // as reported by the API after the last response
  let pending = 0; // estimate for command output the API has not seen yet
  let reported = 0;
  let over = false;
  let lastTurns = 0;
  let reminders = 0;
  let ended = "finished";

  pi.registerTool({
    ...(createBashTool(process.cwd(), {
      exposeSessionEnvironment: false,
      // Only PATH reaches bwrap, so the API key is not in any process the agent can see.
      spawnHook: ({ command, cwd }) => ({
        command: `exec ${[...sandbox, "bash", "-c", command].map(quote).join(" ")}`,
        cwd,
        env: { PATH: "/usr/bin" },
      }),
    }) as any),
    description: "Execute a bash command in the current working directory. Returns stdout and stderr. Optionally provide a timeout in seconds.",
  });

  pi.on("message_end", (event) => {
    const m = event.message as any;
    if (m.role !== "assistant" || !m.usage) return;
    const total = m.usage.input + m.usage.cacheRead + m.usage.cacheWrite + m.usage.output;
    if (total > 0) {
      used = total;
      pending = 0;
    }
  });

  pi.on("tool_call", (event) => {
    if (over && !/^\s*submit-answer\s/.test((event.input as any).command ?? ""))
      return { block: true, reason: "Your context limit is used up. The only command you can still run is submit-answer." };
  });

  pi.on("tool_result", (event) => {
    let text = event.content.map((c) => (c.type === "text" ? c.text : "")).join("");
    // Pi keeps only the last 50 KB, which would lose the best results of the first search. Put the rest back.
    const full = (event.details as any)?.fullOutputPath;
    const note = text.lastIndexOf("\n\n[Showing l");
    if (full && note >= 0) text = readFileSync(full, "utf8").trimEnd() + text.slice(note).replace(/^\n\n\[[^\n]*\]/, "");
    const context = Math.max(400, limit - RESERVE - used - pending) * CHARS_PER_TOKEN;
    const room = Math.min(context, MOST);
    const cut = text.length > room;
    if (cut) text = `${text.slice(0, room)}\n\n[Output cut here: ${room < context ? "it is over 150 KB" : "the rest does not fit in your remaining context"}.]`;
    pending += text.length / CHARS_PER_TOKEN;
    if (cut || full) return { content: [{ type: "text", text }] };
  });

  pi.on("turn_end", (event, ctx) => {
    const total = used + pending;
    const submitted = existsSync(answer);
    writeFileSync(status, JSON.stringify({ context_used: Math.round(total), ended }));
    if (event.outcome !== "completed") return;
    const say = (content: string) => ({
      entries: [...event.entries, { type: "custom_message" as const, customType: "caserate", content, display: true }],
      continue: true,
    });
    const working = event.toolResults.length > 0;

    if (over || total >= limit - RESERVE) {
      over = true;
      ended = "context_limit";
      writeFileSync(status, JSON.stringify({ context_used: Math.round(total), ended }));
      if (submitted || lastTurns >= LAST_TURNS) {
        if (working) ctx.abort();
        return;
      }
      lastTurns++;
      return say(
        "Your context limit is used up and you have not submitted an answer. The only command you can still run is " +
          "submit-answer. Submit the best answer you have now.",
      );
    }
    if (!working) {
      if (submitted || reminders >= REMINDERS) return;
      reminders++;
      return say(`You have not submitted an answer. Submit one with submit-answer. You have about ${n(limit - total)} tokens of context left.`);
    }
    const step = Math.floor(total / limit / STEP);
    if (step > reported) {
      reported = step;
      return say(
        `Context: about ${n(total)} of ${n(limit)} tokens used, ${n(limit - total)} left. ` +
          (submitted ? "You have submitted an answer and can still replace it." : "You have not submitted an answer yet."),
      );
    }
  });
}
