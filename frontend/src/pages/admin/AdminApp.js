import { Link, Navigate, NavLink, Route, Routes } from "react-router-dom";
import { ChartBar, Cube, Package, Receipt, Storefront, SignOut } from "@phosphor-icons/react";
import { useAuth } from "@/context/AuthContext";
import DemoBanner from "@/components/store/DemoBanner";
import { Loading } from "@/components/store/States";
import Dashboard from "./Dashboard";
import Orders from "./Orders";
import OrderDetail from "./OrderDetail";
import Inventory from "./Inventory";
import Products from "./Products";

const NAV = [
  ["Dashboard", "", ChartBar],
  ["Orders", "orders", Receipt],
  ["Inventory", "inventory", Package],
  ["Products & opportunity", "products", Cube],
];

export default function AdminApp() {
  const { user, isLoading, isStaff, logout } = useAuth();
  if (isLoading) return <Loading label="Checking access" />;
  if (!user) return <Navigate to="/login?next=/admin" replace />;
  if (!isStaff) {
    return (
      <div className="container-x py-24">
        <h1 className="text-3xl font-bold">Staff only</h1>
        <p className="mt-3 text-muted-foreground">Your account does not have access to the admin dashboard.</p>
        <Link to="/" className="btn-outline mt-6">Back to the store</Link>
      </div>
    );
  }
  return (
    <div className="dark min-h-screen bg-background text-foreground">
      <DemoBanner dark />
      <div className="flex">
        <aside className="sticky top-0 hidden h-screen w-60 shrink-0 flex-col border-r border-border bg-card md:flex">
          <Link to="/admin" className="border-b border-border px-5 py-5 font-display text-xl font-extrabold">
            Som<span className="text-[#338ced]">Tech</span> <span className="label ml-1">Admin</span>
          </Link>
          <nav className="flex-1 space-y-px p-3" aria-label="Admin">
            {NAV.map(([label, to, Icon]) => (
              <NavLink key={label} to={to} end
                className={({ isActive }) => `flex items-center gap-3 px-3 py-2 text-sm transition-colors ${isActive ? "bg-white/10 text-white" : "text-muted-foreground hover:text-white"}`}>
                <Icon size={18} aria-hidden />{label}
              </NavLink>
            ))}
          </nav>
          <div className="space-y-px border-t border-border p-3 text-sm">
            <Link to="/" className="flex items-center gap-3 px-3 py-2 text-muted-foreground hover:text-white">
              <Storefront size={18} aria-hidden />View store
            </Link>
            <button type="button" onClick={logout} className="flex w-full items-center gap-3 px-3 py-2 text-muted-foreground hover:text-white">
              <SignOut size={18} aria-hidden />Sign out
            </button>
            <p className="px-3 pt-2 text-xs text-muted-foreground">{user.email} · {user.role}</p>
          </div>
        </aside>
        <div className="min-w-0 flex-1">
          <nav className="flex gap-1 overflow-x-auto border-b border-border bg-card p-2 md:hidden" aria-label="Admin mobile">
            {NAV.map(([label, to]) => (
              <NavLink key={label} to={to} end className={({ isActive }) => `whitespace-nowrap px-3 py-1.5 text-sm ${isActive ? "bg-white/10" : "text-muted-foreground"}`}>{label}</NavLink>
            ))}
          </nav>
          <main className="p-4 md:p-8">
            <Routes>
              <Route index element={<Dashboard />} />
              <Route path="orders" element={<Orders />} />
              <Route path="orders/:number" element={<OrderDetail />} />
              <Route path="inventory" element={<Inventory />} />
              <Route path="products" element={<Products />} />
              <Route path="*" element={<Navigate to="/admin" replace />} />
            </Routes>
          </main>
        </div>
      </div>
    </div>
  );
}
