import * as React from "react";
import { cn } from "@/lib/utils";

export function Table({ className, ...props }: React.TableHTMLAttributes<HTMLTableElement>) {
  return (
    <div className="w-full overflow-x-auto">
      <table className={cn("w-full border-collapse text-left text-[14px]", className)} {...props} />
    </div>
  );
}

export function Th({ className, right, ...props }: React.ThHTMLAttributes<HTMLTableCellElement> & { right?: boolean }) {
  return (
    <th
      className={cn("whitespace-nowrap border-b border-line px-4 py-2.5 text-[13px] font-medium text-muted", right && "text-right", className)}
      {...props}
    />
  );
}

export function Td({ className, right, ...props }: React.TdHTMLAttributes<HTMLTableCellElement> & { right?: boolean }) {
  return <td className={cn("border-b border-line px-4 py-3 align-top", right && "num whitespace-nowrap text-right", className)} {...props} />;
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
      className={cn("last:[&>td]:border-b-0", onClick && "cursor-pointer hover:bg-sunken", className)}
      {...props}
    />
  );
}
