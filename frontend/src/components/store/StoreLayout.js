import { useState } from "react";
import { Link, NavLink, Outlet, useNavigate } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { List, MagnifyingGlass, ShoppingBag, User, X } from "@phosphor-icons/react";
import { api } from "@/lib/api";
import { useAuth } from "@/context/AuthContext";
import { useCart } from "@/context/CartContext";
import CartSheet from "./CartSheet";
import DemoBanner from "./DemoBanner";

const NAV = [
  ["Shop all", "/shop"],
  ["Phone", "/shop/phone-accessories"],
  ["Power", "/shop/power-banks"],
  ["Cables", "/shop/cables-adapters"],
  ["Laptop", "/shop/laptop-accessories"],
];

function SearchForm({ onDone }) {
  const navigate = useNavigate();
  const [q, setQ] = useState("");
  return (
    <form
      role="search"
      onSubmit={(e) => {
        e.preventDefault();
        navigate(q.trim() ? `/shop?q=${encodeURIComponent(q.trim())}` : "/shop");
        onDone?.();
      }}
      className="flex w-full items-center border border-border focus-within:ring-2 focus-within:ring-ring"
    >
      <MagnifyingGlass size={16} className="ml-3 text-muted-foreground" aria-hidden />
      <input
        data-testid="search-input"
        value={q}
        onChange={(e) => setQ(e.target.value)}
        placeholder="Search chargers, cables, power banks…"
        aria-label="Search products"
        className="w-full bg-transparent px-3 py-2 text-sm focus:outline-none"
      />
    </form>
  );
}

export default function StoreLayout() {
  const { cart, setOpen } = useCart();
  const { user, isStaff } = useAuth();
  const [menu, setMenu] = useState(false);
  const { data: settings } = useQuery({ queryKey: ["settings"], queryFn: () => api.get("/settings") });

  return (
    <div className="flex min-h-screen flex-col bg-white text-ink">
      <a href="#main" className="sr-only focus:not-sr-only focus:absolute focus:z-50 focus:bg-white focus:p-3">
        Skip to content
      </a>
      <DemoBanner />
      <header className="sticky top-0 z-40 border-b border-border bg-white/95 backdrop-blur-xl">
        <div className="container-x flex h-16 items-center gap-6">
          <button type="button" className="lg:hidden" aria-label="Open menu" onClick={() => setMenu((m) => !m)}>
            {menu ? <X size={22} /> : <List size={22} />}
          </button>
          <Link to="/" data-testid="logo" className="font-display text-2xl font-extrabold tracking-tight">
            Som<span className="text-brand">Tech</span>
          </Link>
          <nav className="hidden items-center gap-6 text-sm lg:flex" aria-label="Main">
            {NAV.map(([label, to]) => (
              <NavLink key={to} to={to} end
                className={({ isActive }) => `transition-colors hover:text-brand ${isActive ? "text-brand" : ""}`}>
                {label}
              </NavLink>
            ))}
          </nav>
          <div className="ml-auto hidden max-w-sm flex-1 md:block"><SearchForm /></div>
          <div className="ml-auto flex items-center gap-1 md:ml-0">
            {isStaff && (
              <Link to="/admin" className="hidden px-3 py-2 text-sm font-medium hover:text-brand sm:block">Admin</Link>
            )}
            <Link to={user ? "/account" : "/login"} data-testid="account-link" aria-label="Account"
              className="p-2 hover:text-brand">
              <User size={22} />
            </Link>
            <button type="button" data-testid="cart-button" onClick={() => setOpen(true)} aria-label="Open cart"
              className="relative p-2 hover:text-brand">
              <ShoppingBag size={22} />
              {cart.item_count > 0 && (
                <span data-testid="cart-count"
                  className="absolute -right-0.5 -top-0.5 flex h-5 min-w-5 items-center justify-center bg-brand px-1 text-[11px] font-semibold text-white">
                  {cart.item_count}
                </span>
              )}
            </button>
          </div>
        </div>
        {menu && (
          <div className="border-t border-border bg-white lg:hidden">
            <div className="container-x space-y-4 py-4">
              <SearchForm onDone={() => setMenu(false)} />
              <nav className="grid grid-cols-2 gap-px border border-border bg-border text-sm" aria-label="Mobile">
                {NAV.map(([label, to]) => (
                  <Link key={to} to={to} onClick={() => setMenu(false)} className="bg-white p-3 hover:text-brand">{label}</Link>
                ))}
                <Link to="/track" onClick={() => setMenu(false)} className="bg-white p-3 hover:text-brand">Track order</Link>
                {isStaff && <Link to="/admin" onClick={() => setMenu(false)} className="bg-white p-3 hover:text-brand">Admin</Link>}
              </nav>
            </div>
          </div>
        )}
      </header>

      <main id="main" className="flex-1"><Outlet /></main>

      <footer className="mt-24 border-t border-border bg-secondary">
        <div className="container-x grid gap-10 py-14 md:grid-cols-12">
          <div className="md:col-span-5">
            <p className="font-display text-2xl font-extrabold">Som<span className="text-brand">Tech</span></p>
            <p className="mt-3 max-w-sm text-sm text-muted-foreground">
              {settings?.tagline || "Technology that works where you are."} Tested accessories, honest stock levels
              and delivery across Somaliland and Somalia.
            </p>
          </div>
          <div className="md:col-span-3">
            <p className="label mb-3">Shop</p>
            <ul className="space-y-2 text-sm">
              <li><Link className="hover:text-brand" to="/shop">All products</Link></li>
              <li><Link className="hover:text-brand" to="/track">Track an order</Link></li>
              <li><Link className="hover:text-brand" to="/account">Your account</Link></li>
            </ul>
          </div>
          <div className="md:col-span-4">
            <p className="label mb-3">Contact</p>
            <ul className="space-y-2 text-sm text-muted-foreground">
              <li>{settings?.address}</li>
              <li>{settings?.phone}</li>
              <li>{settings?.email}</li>
            </ul>
          </div>
        </div>
        <div className="border-t border-border">
          <p className="container-x py-5 text-xs text-muted-foreground">
            Prices in {settings?.currency || "USD"}. Pay by cash on delivery, Zaad / eDahab or bank transfer.
          </p>
        </div>
      </footer>
      <CartSheet />
    </div>
  );
}
