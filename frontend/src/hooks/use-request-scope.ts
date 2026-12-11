"use client";

import { useEffect, useState } from "react";
import { createRequestScope } from "@/lib/request-scope";

export function useRequestScope() {
  const [scope] = useState(createRequestScope);
  useEffect(() => () => scope.cancel(), [scope]);
  return scope;
}
