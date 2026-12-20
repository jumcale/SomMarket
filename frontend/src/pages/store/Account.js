import { Link, Navigate } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { date, money } from "@/lib/format";
import { useAuth } from "@/context/AuthContext";
import { StatusBadge } from "@/components/store/OrderTimeline";
import { Loading } from "@/components/store/States";
import { LOGOUT } from "@/constants/testIds";

export default function Account() {
  const { user, isLoading, isStaff, logout } = useAuth();
  const { data, isLoading: ordersLoading } = useQuery({
    queryKey: ["account", "orders"], queryFn: () => api.get("/account/orders"), enabled: Boolean(user),
  });
  if (isLoading) return <Loading />;
  if (!user) return <Navigate to="/login?next=/account" replace />;

  return (
    <div className="container-x py-16">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <p className="label">Account</p>
          <h1 className="mt-2 text-4xl font-extrabold">{user.name}</h1>
          <p className="text-muted-foreground">{user.email}</p>
        </div>
        <div className="flex gap-3">
          {isStaff && <Link to="/admin" className="btn-primary">Open admin</Link>}
          <button type="button" className="btn-outline" data-testid={LOGOUT.button} onClick={logout}>Sign out</button>
        </div>
      </div>
      <h2 className="mt-12 text-2xl font-bold">Your orders</h2>
      {ordersLoading ? <Loading /> : data?.items.length ? (
        <ul className="mt-6 divide-y divide-border border border-border">
          {data.items.map((o) => (
            <li key={o.order_number} className="flex flex-wrap items-center justify-between gap-4 p-5">
              <div>
                <p className="font-display font-semibold">{o.order_number}</p>
                <p className="text-sm text-muted-foreground">{date(o.created_at)} · {o.items.length} item(s)</p>
              </div>
              <StatusBadge status={o.status} />
              <span className="font-semibold">{money(o.total_cents)}</span>
              <Link className="text-sm text-brand underline"
                to={`/track?order=${o.order_number}&email=${encodeURIComponent(o.customer_email)}`}>Track</Link>
            </li>
          ))}
        </ul>
      ) : (
        <p className="mt-6 text-muted-foreground">No orders yet. <Link to="/shop" className="text-brand underline">Start shopping</Link></p>
      )}
    </div>
  );
}
