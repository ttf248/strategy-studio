"use client";

import { useSearchParams } from "next/navigation";
import { Suspense, useEffect } from "react";

type QueryParametersProps = { onChange: (query: string) => void };

function QueryParametersReader({ onChange }: QueryParametersProps) {
  const query = useSearchParams().toString();
  useEffect(() => { onChange(query); }, [query, onChange]);
  return null;
}

/** 只有 URL 读取等待客户端，父页面保留原本的静态等待态或正文。 */
export function QueryParameters(props: QueryParametersProps) {
  return <Suspense fallback={null}><QueryParametersReader {...props} /></Suspense>;
}
