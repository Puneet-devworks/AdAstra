"use client";

import { useEffect, useState } from "react";
import { apiClient } from "@/services/apiClient";
import type { HealthResponse } from "@/types/api";

export function useApiHealth() {
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    apiClient
      .getHealth()
      .then((res) => {
        if (active) setHealth(res);
      })
      .catch((err: unknown) => {
        if (active) setError(err instanceof Error ? err.message : "Unknown error");
      });
    return () => {
      active = false;
    };
  }, []);

  return { health, error };
}
