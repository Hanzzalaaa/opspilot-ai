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

// Grouped by what the person came to do: decide, work a module, or look after the system.
const NAV = [
  {
    group: "Today",
    items: [
      { href: "/", label: "Overview", icon: LayoutDashboard },
      { href: "/approvals", label: "Approvals", icon: CheckSquare },
    ],
  },
  {
    group: "Automations",
    items: [
      { href: "/recruitment", label: "Recruitment", icon: Users },
      { href: "/sales", label: "Sales", icon: TrendingUp },
      { href: "/finance", label: "Finance", icon: Wallet },
    ],
  },
  {
    group: "System",
    items: [
      { href: "/executions", label: "Workflow runs", icon: Activity },
      { href: "/integrations", label: "Integrations", icon: Plug },
      { href: "/knowledge", label: "Knowledge base", icon: BookOpen },
      { href: "/audit", label: "Audit log", icon: ScrollText },
      { href: "/settings", label: "Settings", icon: Settings },
    ],
  },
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

  if (!user) return <div className="grid min-h-screen place-items-center text-[14px] text-muted">Loading…</div>;

  const pending = overview.data?.pending_approvals ?? 0;
  return (
    <div className="flex min-h-screen">
      <aside className="fixed inset-y-0 left-0 z-30 flex w-60 flex-col bg-rail text-rail-text">
        <div className="flex h-16 items-center gap-2.5 px-5">
          <span className="grid size-8 place-items-center rounded-lg bg-wait text-[13px] font-bold text-rail">OP</span>
          <span className="display text-[17px] font-semibold text-white">OpsPilot</span>
        </div>
        <nav className="flex-1 overflow-y-auto px-3 pb-3" aria-label="Main">
          {NAV.map((section) => (
            <div key={section.group} className="mt-4 first:mt-1">
              <p className="px-2.5 pb-1.5 text-[12px] font-medium text-[#77818a]">{section.group}</p>
              <div className="space-y-0.5">
                {section.items.map((item) => {
                  const active = item.href === "/" ? pathname === "/" : pathname.startsWith(item.href);
                  return (
                    <Link
                      key={item.href}
                      href={item.href}
                      aria-current={active ? "page" : undefined}
                      className={cn(
                        "flex h-9 items-center gap-2.5 rounded-lg px-2.5 text-[14px] transition-colors focus-visible:outline-white",
                        active ? "bg-rail-2 font-medium text-white" : "hover:bg-rail-2 hover:text-white",
                      )}
                    >
                      <item.icon className={cn("size-[18px] shrink-0", active && "text-wait")} />
                      <span className="flex-1 truncate">{item.label}</span>
                      {item.href === "/approvals" && pending > 0 ? (
                        <span className="num rounded-full bg-wait px-2 text-[12px] font-semibold leading-5 text-rail" aria-label={`${pending} waiting`}>
                          {pending}
                        </span>
                      ) : null}
                    </Link>
                  );
                })}
              </div>
            </div>
          ))}
        </nav>
        <div className="m-3 rounded-xl bg-rail-2 p-3">
          <p className="truncate text-[14px] font-medium text-white">{user.name}</p>
          <p className="truncate text-[13px]">{label(user.role)}</p>
          <button type="button" onClick={signOut} className="mt-2 inline-flex items-center gap-1.5 text-[13px] hover:text-white focus-visible:outline-white">
            <LogOut className="size-4" /> Sign out
          </button>
        </div>
      </aside>
      <main className="ml-60 min-w-0 flex-1 px-8 py-7">
        <div className="mx-auto max-w-[1360px]">{children}</div>
      </main>
    </div>
  );
}
