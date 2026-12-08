import * as React from "react";
import { cn } from "@/lib/utils";

export function Table({ className, ...props }: React.TableHTMLAttributes<HTMLTableElement>) {
  return (
    <div className="w-full overflow-x-auto">
      <table className={cn("w-full border-collapse text-left text-[13px]", className)} {...props} />
    </div>
  );
}

export function Th({ className, right, ...props }: React.ThHTMLAttributes<HTMLTableCellElement> & { right?: boolean }) {
  return (
    <th
      className={cn("whitespace-nowrap border-b border-line bg-zinc-50 px-3 py-2 text-[11px] font-semibold uppercase tracking-wide text-muted", right && "text-right", className)}
      {...props}
    />
  );
}

export function Td({ className, right, ...props }: React.TdHTMLAttributes<HTMLTableCellElement> & { right?: boolean }) {
  return <td className={cn("border-b border-line px-3 py-2 align-top", right && "num whitespace-nowrap text-right", className)} {...props} />;
}

export function Tr({ className, onClick, ...props }: React.HTMLAttributes<HTMLTableRowElement>) {
  return (
    <tr
      onClick={onClick}
      tabIndex={onClick ? 0 : undefined}
      onKeyDown={
        onClick
          ? (e) => {
              if (e.key === "Enter" && e.target === e.currentTarget) e.currentTarget.click();
            }
          : undefined
      }
      className={cn("last:[&>td]:border-b-0", onClick && "cursor-pointer hover:bg-zinc-50", className)}
      {...props}
    />
  );
}
