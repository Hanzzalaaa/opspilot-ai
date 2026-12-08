"use client";

import * as React from "react";
import { Button } from "@/components/ui/button";
import { Field, Input, Select, Textarea } from "@/components/ui/input";
import { Notice } from "@/components/data-state";
import { errorMessage } from "@/lib/api";
import { cn } from "@/lib/utils";

export interface FormField {
  name: string;
  label: string;
  /** "decimal" stays a string (money is never parsed to a float); "list" is comma-separated; "month" is YYYY-MM. */
  type?: "text" | "email" | "textarea" | "integer" | "decimal" | "checkbox" | "select" | "list" | "file" | "month" | "date";
  options?: { value: string; label: string }[];
  required?: boolean;
  placeholder?: string;
  hint?: string;
  wide?: boolean;
  initial?: string | boolean;
  accept?: string;
}

export type FormValues = Record<string, string | number | boolean | string[] | File | undefined>;

function blank(fields: FormField[]): Record<string, string | boolean> {
  return Object.fromEntries(fields.map((f) => [f.name, f.initial ?? (f.type === "checkbox" ? false : "")]));
}

/**
 * A small form built from a field list. Empty optional fields are left out, so the API's own defaults apply.
 * The server's error message is shown under the form.
 */
export function QuickForm({ fields, submit, onSubmit, columns = 2, className }: { fields: FormField[]; submit: string; onSubmit: (values: FormValues) => Promise<void>; columns?: 1 | 2 | 3 | 4; className?: string }) {
  const [values, setValues] = React.useState(() => blank(fields));
  const [files, setFiles] = React.useState<Record<string, File | undefined>>({});
  const [busy, setBusy] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);
  const formRef = React.useRef<HTMLFormElement>(null);

  const set = (name: string, v: string | boolean) => setValues((old) => ({ ...old, [name]: v }));

  async function handle(e: React.FormEvent) {
    e.preventDefault();
    const out: FormValues = {};
    for (const f of fields) {
      const raw = values[f.name];
      if (f.type === "file") out[f.name] = files[f.name];
      else if (f.type === "checkbox") out[f.name] = Boolean(raw);
      else {
        const text = String(raw ?? "").trim();
        if (!text) continue;
        if (f.type === "integer") out[f.name] = Number.parseInt(text, 10);
        else if (f.type === "list") out[f.name] = text.split(",").map((s) => s.trim()).filter(Boolean);
        else out[f.name] = text;
      }
    }
    setBusy(true);
    setError(null);
    try {
      await onSubmit(out);
      setValues(blank(fields));
      setFiles({});
      formRef.current?.reset();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  const grid = { 1: "grid-cols-1", 2: "grid-cols-2", 3: "grid-cols-3", 4: "grid-cols-4" }[columns];
  return (
    <form ref={formRef} onSubmit={handle} className={cn("space-y-3", className)}>
      <div className={cn("grid gap-3", grid)}>
        {fields.map((f) => {
          const common = { required: f.required, placeholder: f.placeholder };
          const span = f.wide || f.type === "textarea" ? "col-span-full" : undefined;
          if (f.type === "checkbox")
            return (
              <label key={f.name} className={cn("flex items-center gap-2 self-end pb-1.5 text-[14px] text-ink-2", span)}>
                <input type="checkbox" className="size-3.5 accent-(--color-accent)" checked={Boolean(values[f.name])} onChange={(e) => set(f.name, e.target.checked)} />
                {f.label}
              </label>
            );
          return (
            <Field key={f.name} label={f.required ? `${f.label} *` : f.label} hint={f.hint} className={span}>
              {f.type === "textarea" ? (
                <Textarea {...common} value={String(values[f.name] ?? "")} onChange={(e) => set(f.name, e.target.value)} />
              ) : f.type === "select" ? (
                <Select required={f.required} value={String(values[f.name] ?? "")} onChange={(e) => set(f.name, e.target.value)}>
                  <option value="">{f.placeholder ?? "Select…"}</option>
                  {f.options?.map((o) => (
                    <option key={o.value} value={o.value}>
                      {o.label}
                    </option>
                  ))}
                </Select>
              ) : f.type === "file" ? (
                <Input type="file" required={f.required} accept={f.accept} onChange={(e) => setFiles((old) => ({ ...old, [f.name]: e.target.files?.[0] }))} />
              ) : (
                <Input
                  {...common}
                  type={f.type === "email" ? "email" : f.type === "integer" ? "number" : f.type === "month" ? "month" : f.type === "date" ? "date" : "text"}
                  inputMode={f.type === "decimal" ? "decimal" : undefined}
                  pattern={f.type === "decimal" ? "\\d+(\\.\\d{1,2})?" : f.type === "month" ? "\\d{4}-\\d{2}" : undefined}
                  title={f.type === "decimal" ? "An amount such as 1500.00" : undefined}
                  min={f.type === "integer" ? 0 : undefined}
                  value={String(values[f.name] ?? "")}
                  onChange={(e) => set(f.name, e.target.value)}
                />
              )}
            </Field>
          );
        })}
      </div>
      {error ? <Notice tone="error">{error}</Notice> : null}
      <Button type="submit" variant="primary" busy={busy}>
        {submit}
      </Button>
    </form>
  );
}
