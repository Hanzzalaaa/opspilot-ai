"use client";

import * as React from "react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { Activity, BookOpen, CheckSquare, LayoutDashboard, LogOut, Plug, ScrollText, Settings, TrendingUp, Users, Wallet } from "lucide-react";
import { clearSession, getToken, getUser, type SessionUser } from "@/lib/api";
import { label } from "@/lib/format";
import type { Overview } from "@/lib/types";
import { useApi } from "@/lib/use-api";
import { cn } from "@/lib/utils";

const NAV = [
  { href: "/", label: "Overview", icon: LayoutDashboard },
  { href: "/recruitment", label: "Recruitment", icon: Users },
  { href: "/sales", label: "Sales", icon: TrendingUp },
  { href: "/finance", label: "Finance", icon: Wallet },
  { href: "/approvals", label: "Approvals", icon: CheckSquare },
  { href: "/executions", label: "Workflow Executions", icon: Activity },
  { href: "/integrations", label: "Integrations", icon: Plug },
  { href: "/knowledge", label: "Knowledge Base", icon: BookOpen },
  { href: "/audit", label: "Audit Logs", icon: ScrollText },
  { href: "/settings", label: "Settings", icon: Settings },
];

export function signOut() {
  clearSession();
  window.location.assign("/login");
}

export function AppShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const router = useRouter();
  const [user, setUser] = React.useState<SessionUser | null>(null);

  React.useEffect(() => {
    if (!getToken()) router.replace("/login");
    else setUser(getUser());
  }, [router]);

  // The pending count beside "Approvals". Re-read whenever the page changes.
  const overview = useApi<Overview>(user ? "/api/overview" : null);
  const refreshOverview = overview.refresh;
  React.useEffect(() => refreshOverview(), [pathname, refreshOverview]);

  if (!user) return <div className="grid min-h-screen place-items-center text-[13px] text-muted">Loading…</div>;

  const pending = overview.data?.pending_approvals ?? 0;
  return (
    <div className="flex min-h-screen">
      <aside className="fixed inset-y-0 left-0 z-30 flex w-56 flex-col border-r border-line bg-surface">
        <div className="flex h-12 items-center gap-2 border-b border-line px-4">
          <span className="grid size-6 place-items-center rounded bg-accent text-[11px] font-bold text-white">OP</span>
          <span className="text-[13px] font-semibold tracking-tight">OpsPilot AI</span>
        </div>
        <nav className="flex-1 space-y-0.5 overflow-y-auto p-2" aria-label="Main">
          {NAV.map((item) => {
            const active = item.href === "/" ? pathname === "/" : pathname.startsWith(item.href);
            return (
              <Link
                key={item.href}
                href={item.href}
                aria-current={active ? "page" : undefined}
                className={cn(
                  "flex h-8 items-center gap-2.5 rounded-md px-2.5 text-[13px] transition-colors",
                  active ? "bg-accent-soft font-medium text-accent" : "text-ink-2 hover:bg-zinc-100",
                )}
              >
                <item.icon className="size-4 shrink-0" />
                <span className="flex-1 truncate">{item.label}</span>
                {item.href === "/approvals" && pending > 0 ? (
                  <span className="num rounded bg-amber-100 px-1.5 text-[11px] font-semibold text-amber-800" aria-label={`${pending} pending`}>
                    {pending}
                  </span>
                ) : null}
              </Link>
            );
          })}
        </nav>
        <div className="border-t border-line p-3">
          <p className="truncate text-[13px] font-medium">{user.name}</p>
          <p className="truncate text-xs text-muted">{label(user.role)}</p>
          <button type="button" onClick={signOut} className="mt-2 inline-flex items-center gap-1.5 text-xs text-muted hover:text-ink">
            <LogOut className="size-3.5" /> Sign out
          </button>
        </div>
      </aside>
      <main className="ml-56 min-w-0 flex-1 px-6 py-5">
        <div className="mx-auto max-w-[1400px]">{children}</div>
      </main>
    </div>
  );
}
