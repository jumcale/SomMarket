import { createContext, useCallback, useContext, useMemo } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/lib/api";

const AuthContext = createContext(null);
const STAFF_ROLES = ["staff", "manager", "admin"];

export function AuthProvider({ children }) {
  const queryClient = useQueryClient();
  const { data: user, isLoading } = useQuery({
    queryKey: ["me"],
    queryFn: () => api.get("/auth/me").catch((err) => {
      if (err.status === 401) return null;
      throw err;
    }),
    retry: false,
  });

  const setUser = useCallback((next) => queryClient.setQueryData(["me"], next), [queryClient]);

  const logout = useCallback(async () => {
    await api.post("/auth/logout").catch(() => {});
    setUser(null);
    queryClient.removeQueries({ queryKey: ["account"] });
    queryClient.removeQueries({ queryKey: ["admin"] });
  }, [queryClient, setUser]);

  const value = useMemo(() => ({
    user: user || null,
    isLoading,
    isStaff: STAFF_ROLES.includes(user?.role),
    setUser,
    logout,
  }), [user, isLoading, setUser, logout]);

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export const useAuth = () => useContext(AuthContext);
