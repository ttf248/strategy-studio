"use client";


import Image from "next/image";


export function PlatformImage({
  src,
  size = 24,
  priority = false,
}: {
  src: string;
  size?: number;
  priority?: boolean;
}) {
  return <Image src={src} alt="" width={size} height={size} priority={priority} />;
}
