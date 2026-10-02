import type { HTMLAttributes, ReactNode } from "react";
import { Banner } from "@cloudflare/kumo";

type Tone = "info" | "warn" | "critical";

const VARIANT = { info: "default", warn: "alert", critical: "error" } as const;

/** Page notice: Cloudflare Kumo Banner. The tone says how serious it is; role keeps the announcement semantics. */
export function Notice({ tone = "info", children, className, ...rest }: { tone?: Tone; children: ReactNode } & Omit<HTMLAttributes<HTMLDivElement>, "children">) {
  return (
    <Banner variant={VARIANT[tone]} className={`console-notice ${className ?? ""}`.trim()} description={<div className="notice__body">{children}</div>} {...rest} />
  );
}
