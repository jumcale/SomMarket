import { Link } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { ArrowRight, CreditCard, DeviceMobile, Storefront, Truck } from "@phosphor-icons/react";
import { api } from "@/lib/api";
import { ProductGrid } from "@/components/store/ProductCard";
import { ErrorState, Loading } from "@/components/store/States";

const HERO = "https://images.unsplash.com/photo-1628911771814-5d61388efbf7?crop=entropy&cs=srgb&fm=jpg&q=80&w=1600";

const PROMISES = [
  [Truck, "Same-day Hargeisa delivery", "Motorbike delivery in 1–2 days, free over $75."],
  [DeviceMobile, "Zaad & eDahab", "Pay from your wallet, verified by our team."],
  [CreditCard, "Cash on delivery", "Pay the courier when your order arrives."],
  [Storefront, "Real stock levels", "What you see is what is on our shelves."],
];

// Bento layouts by tile count: the first tile is always the large one (asymmetric grid).
const BENTO = {
  1: ["md:col-span-12 md:row-span-2"],
  2: ["md:col-span-7 md:row-span-2", "md:col-span-5 md:row-span-2"],
  3: ["md:col-span-6 md:row-span-2", "md:col-span-6", "md:col-span-6"],
  4: ["md:col-span-6 md:row-span-2", "md:col-span-6", "md:col-span-3", "md:col-span-3"],
  5: ["md:col-span-6 md:row-span-2", "md:col-span-3", "md:col-span-3", "md:col-span-3", "md:col-span-3"],
};

export default function Home() {
  const { data, isLoading, error } = useQuery({ queryKey: ["home"], queryFn: () => api.get("/home") });
  if (isLoading) return <Loading />;
  if (error) return <ErrorState error={error} />;

  const categories = [...data.categories].sort((a, b) => b.product_count - a.product_count);
  // Only categories customers can actually buy from; never advertise an empty shelf.
  const withStock = categories.filter((c) => c.product_count > 0);
  const tiles = (withStock.length ? withStock : categories).slice(0, 5);
  const spans = BENTO[tiles.length] || BENTO[5];
  const best = data.best_sellers_available ? data.best_sellers : data.new_arrivals;

  return (
    <>
      <section className="border-b border-border">
        <div className="grid lg:grid-cols-12">
          <div className="container-x flex flex-col justify-center py-16 lg:col-span-6 lg:py-24 lg:pl-[max(2rem,calc((100vw-80rem)/2+2rem))]">
            <p className="label">Hargeisa · Somaliland · Somalia</p>
            <h1 className="mt-5 text-4xl font-extrabold leading-[1.05] sm:text-5xl lg:text-6xl">
              Technology that works <span className="text-brand">where you are.</span>
            </h1>
            <p className="mt-6 max-w-lg text-lg text-muted-foreground">
              Chargers, power banks, cables and accessories, chosen for power cuts, long commutes and real
              everyday use. Delivered fast, paid the way you prefer.
            </p>
            <div className="mt-8 flex flex-wrap gap-3">
              <Link to="/shop" data-testid="hero-shop" className="btn-primary">Shop all products <ArrowRight size={16} /></Link>
              <Link to="/track" className="btn-outline">Track an order</Link>
            </div>
          </div>
          <div className="relative min-h-[320px] lg:col-span-6">
            <img src={HERO} alt="Headphones, chargers and accessories laid out on a desk"
              className="absolute inset-0 h-full w-full object-cover" />
          </div>
        </div>
      </section>

      <section className="border-b border-border">
        <ul className="container-x grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 lg:divide-x lg:divide-border">
          {PROMISES.map(([Icon, title, body]) => (
            <li key={title} className="flex gap-3 py-6 lg:px-5 lg:first:pl-0">
              <Icon size={24} className="shrink-0 text-brand" aria-hidden />
              <div>
                <p className="text-sm font-semibold">{title}</p>
                <p className="text-sm text-muted-foreground">{body}</p>
              </div>
            </li>
          ))}
        </ul>
      </section>

      <section className="container-x pt-20">
        <div className="flex items-end justify-between gap-4">
          <div>
            <p className="label">Categories</p>
            <h2 className="mt-2 text-2xl font-bold sm:text-3xl lg:text-4xl">Shop by need</h2>
          </div>
          <Link to="/shop" className="text-sm font-medium hover:text-brand">All categories →</Link>
        </div>
        <div className="mt-8 grid grid-cols-1 gap-4 md:auto-rows-[200px] md:grid-cols-12">
          {tiles.map((c, i) => (
            <Link key={c.slug} to={`/shop/${c.slug}`} data-testid="category-tile"
              className={`group relative min-h-[200px] overflow-hidden bg-ink ${spans[i]}`}>
              <img src={c.image} alt="" loading="lazy"
                className="absolute inset-0 h-full w-full object-cover opacity-70 transition-transform duration-300 group-hover:scale-[1.02]" />
              <div className="absolute inset-0 bg-black/40" />
              <div className="relative flex h-full flex-col justify-end p-6 text-white">
                <p className="text-xs uppercase tracking-[0.2em] text-white/80">{c.product_count} products</p>
                <h3 className="mt-1 text-2xl font-bold">{c.name}</h3>
                <p className="text-sm text-white/85">{c.tagline}</p>
              </div>
            </Link>
          ))}
        </div>
      </section>

      <section className="container-x pt-20">
        <p className="label">{data.best_sellers_available ? "From real orders" : "New in"}</p>
        <h2 className="mt-2 text-2xl font-bold sm:text-3xl lg:text-4xl">
          {data.best_sellers_available ? "Best sellers" : "New arrivals"}
        </h2>
        <p className="mt-2 text-sm text-muted-foreground">{data.labels?.best_sellers_note}</p>
        <div className="mt-8"><ProductGrid products={best.slice(0, 8)} /></div>
      </section>

      {data.deals.length > 0 && (
        <section className="container-x pt-20">
          <p className="label">Below typical local prices</p>
          <h2 className="mt-2 text-2xl font-bold sm:text-3xl lg:text-4xl">Good value</h2>
          <div className="mt-8"><ProductGrid products={data.deals.slice(0, 4)} /></div>
        </section>
      )}
    </>
  );
}
