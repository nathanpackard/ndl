// Keeping an eye on the shared copy, so the person is told what to do instead of having to think to ask.
import { useCallback, useEffect, useState } from "react";
import { contextsApi, problem } from "./client";
import type { components } from "./schema";

export type ShareStatus = components["schemas"]["ShareStatus"];

export function useSharing(id = "", everyMs = 60_000) {
  const [status, setStatus] = useState<ShareStatus>();
  const [error, setError] = useState("");

  const look = useCallback(async () => {
    const { data, error } = await contextsApi.GET("/api/sharing", { params: { query: { id, look: true } } });
    if (!data) return setError(problem(error));
    setError("");
    setStatus(data);
  }, [id]);

  // now, every so often while the page is in view, and on coming back to it
  useEffect(() => {
    setStatus(undefined);
    const seen = () => {
      if (document.visibilityState !== "hidden") look();
    };
    look();
    const timer = setInterval(seen, everyMs);
    window.addEventListener("focus", seen);
    return () => {
      clearInterval(timer);
      window.removeEventListener("focus", seen);
    };
  }, [look, everyMs]);

  return { status, setStatus, look, error };
}

export type Sharing = ReturnType<typeof useSharing>;

/** For an icon: how many versions are waiting to come in, "!" when something needs the person, else nothing. */
export const shareBadge = (s?: ShareStatus): number | string => (!s?.address ? 0 : s.incoming || (s.unsent || s.unsaved ? "•" : 0));

const names = (who: string[]) => (who.length === 0 ? "Someone" : who.length > 2 ? `${who[0]} and others` : who.join(" and "));

/** What to tell the person, and the one thing to do about it. */
export function nextStep(s: ShareStatus, noun: string): { say: string; act: "share" | "get" | "send" | "both" | null; label: string } {
  if (!s.address) return { say: `This ${noun} is only on this computer. To share it, make an empty repository (for example on GitHub) and paste its address.`, act: "share", label: "Share it" };
  if (!s.reachable) return { say: "Can't reach the shared copy just now. Your work is safe here; it will be checked again shortly.", act: null, label: "" };
  const mine = s.unsent > 0 || s.unsaved > 0;
  const theirs = `${names(s.who)} sent ${s.incoming === 1 ? "a change" : `${s.incoming} changes`}.`;
  if (s.incoming && mine) return { say: `${theirs} You have work of your own to send too.`, act: "both", label: "Bring theirs in and send mine" };
  if (s.incoming) return { say: theirs, act: "get", label: "Bring it in" };
  if (mine) return { say: "You have work the others don't have yet.", act: "send", label: "Send my work" };
  return { say: "You're up to date.", act: null, label: "" };
}

/** The marker for saved work the shared copy doesn't have yet ("" when there is none). */
export const unsentText = (n: number): string => (n > 0 ? `${n} saved ${n === 1 ? "change" : "changes"} not sent` : "");
