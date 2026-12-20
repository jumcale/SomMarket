import { createContext, useCallback, useContext, useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { api } from "@/lib/api";

const CartContext = createContext(null);
const EMPTY = { lines: [], subtotal_cents: 0, item_count: 0, free_shipping_threshold_cents: 7500 };

export function CartProvider({ children }) {
  const queryClient = useQueryClient();
  const [open, setOpen] = useState(false);
  const { data: cart = EMPTY, isLoading } = useQuery({
    queryKey: ["cart"], queryFn: () => api.get("/cart"),
  });

  const onSuccess = (next) => queryClient.setQueryData(["cart"], next);
  const onError = (err) => toast.error(err.message);

  const addMutation = useMutation({
    mutationFn: ({ productId, quantity }) =>
      api.post("/cart/items", { product_id: productId, quantity }),
    onSuccess: (next) => {
      onSuccess(next);
      setOpen(true);
    },
    onError,
  });
  const updateMutation = useMutation({
    mutationFn: ({ productId, quantity }) =>
      quantity > 0
        ? api.patch(`/cart/items/${productId}`, { quantity })
        : api.delete(`/cart/items/${productId}`),
    onSuccess,
    onError,
  });

  const add = useCallback((productId, quantity = 1) =>
    addMutation.mutateAsync({ productId, quantity }).catch(() => {}), [addMutation]);
  const update = useCallback((productId, quantity) =>
    updateMutation.mutate({ productId, quantity }), [updateMutation]);
  const refresh = useCallback(() =>
    queryClient.invalidateQueries({ queryKey: ["cart"] }), [queryClient]);

  const value = useMemo(() => ({
    cart, isLoading, open, setOpen, add, update, refresh,
    busy: addMutation.isPending || updateMutation.isPending,
  }), [cart, isLoading, open, add, update, refresh, addMutation.isPending, updateMutation.isPending]);

  return <CartContext.Provider value={value}>{children}</CartContext.Provider>;
}

export const useCart = () => useContext(CartContext);
