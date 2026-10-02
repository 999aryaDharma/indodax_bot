import { forwardRef } from "react";
import type { ButtonHTMLAttributes } from "react";
import { Button as KumoButton } from "@cloudflare/kumo";

type Variant = "primary" | "secondary" | "destructive" | "ghost";
type Size = "sm" | "md";

export type ButtonProps = Omit<ButtonHTMLAttributes<HTMLButtonElement>, "color"> & {
  variant?: Variant;
  size?: Size;
};

/** Console button: Cloudflare Kumo Button, so the dashboard follows the Cloudflare design language. */
export const Button = forwardRef<HTMLButtonElement, ButtonProps>(function Button(
  { variant = "secondary", size = "md", type = "button", ...rest },
  ref,
) {
  return <KumoButton ref={ref} type={type} variant={variant} size={size === "sm" ? "sm" : "base"} {...rest} />;
});
