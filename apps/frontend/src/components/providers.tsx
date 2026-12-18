"use client";

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  createContext,
  type ReactNode,
  useContext,
  useEffect,
  useState,
  useSyncExternalStore,
} from "react";
import { Session } from "@/lib/session";

const SessionContext = createContext<Session | null>(null);
type Notice = { text: string; kind: "status" | "alert" };
const NoticeContext = createContext<(text: string, kind?: Notice["kind"]) => void>(() => {});

export function useSession() {
  const session = useContext(SessionContext);
  if (!session) throw new Error("Missing session provider.");
  const state = useSyncExternalStore(session.subscribe, session.read, session.serverSnapshot);
  return { state, session };
}

export function useNotice() {
  return useContext(NoticeContext);
}

export function Providers({ children }: { children: ReactNode }) {
  const [notice, setNotice] = useState<Notice>();
  const [client] = useState(
    () =>
      new QueryClient({
        defaultOptions: {
          queries: { staleTime: 15_000, retry: false },
          mutations: { retry: false, gcTime: 0 },
        },
      }),
  );
  const [session] = useState(
    () =>
      new Session(() => {
        void client.cancelQueries();
        client.clear();
      }),
  );

  useEffect(() => {
    try {
      if (localStorage.getItem("nexus-theme") === "light")
        document.documentElement.dataset.theme = "light";
    } catch {
      // Use the dark default if storage is unavailable.
    }
    window.addEventListener("storage", session.onBrowserSessionChange);
    void session.restore();
    return () => window.removeEventListener("storage", session.onBrowserSessionChange);
  }, [session]);

  useEffect(() => {
    if (!notice) return;
    const timeout = window.setTimeout(() => setNotice(undefined), 5000);
    return () => window.clearTimeout(timeout);
  }, [notice]);

  return (
    <QueryClientProvider client={client}>
      <SessionContext.Provider value={session}>
        <NoticeContext.Provider value={(text, kind = "status") => setNotice({ text, kind })}>
          {children}
          {notice && (
            <div
              role={notice.kind}
              className="fixed right-4 bottom-4 z-50 max-w-sm rounded-[var(--radius)] border border-line bg-raised px-4 py-3 shadow-[var(--popover-shadow)]"
            >
              {notice.text}
            </div>
          )}
        </NoticeContext.Provider>
      </SessionContext.Provider>
    </QueryClientProvider>
  );
}
