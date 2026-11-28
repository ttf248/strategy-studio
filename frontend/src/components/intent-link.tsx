"use client";

import Link from "next/link";
import { useState, type ComponentProps } from "react";

type IntentLinkProps = Omit<ComponentProps<typeof Link>, "prefetch" | "legacyBehavior">;

/** 首次悬停或聚焦后启用 Next 原生预取；目标变化时重新等待意图。 */
export function IntentLink({ href, as, onMouseEnter, onFocus, ...props }: IntentLinkProps) {
  const [intent, setIntent] = useState(() => ({ href, as, enabled: false }));
  if (intent.href !== href || intent.as !== as) {
    setIntent({ href, as, enabled: false });
  }
  const enable = () => setIntent(current => current.href === href && current.as === as && current.enabled
    ? current : { href, as, enabled: true });

  return (
    <Link
      {...props}
      href={href}
      as={as}
      prefetch={intent.href === href && intent.as === as && intent.enabled ? null : false}
      onMouseEnter={event => {
        onMouseEnter?.(event);
        if (!event.defaultPrevented) enable();
      }}
      onFocus={event => {
        onFocus?.(event);
        if (!event.defaultPrevented) enable();
      }}
    />
  );
}
