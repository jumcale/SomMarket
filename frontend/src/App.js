import { lazy, Suspense, useEffect } from "react";
import { BrowserRouter, Route, Routes, useLocation } from "react-router-dom";
import { Toaster } from "sonner";
import { AuthProvider } from "@/context/AuthContext";
import { CartProvider } from "@/context/CartContext";
import StoreLayout from "@/components/store/StoreLayout";
import { Loading } from "@/components/store/States";
import Home from "@/pages/store/Home";
import Catalogue from "@/pages/store/Catalogue";
import Product from "@/pages/store/Product";
import Checkout from "@/pages/store/Checkout";
import OrderConfirmation from "@/pages/store/OrderConfirmation";
import TrackOrder from "@/pages/store/TrackOrder";
import Login from "@/pages/store/Login";
import Account from "@/pages/store/Account";
import NotFound from "@/pages/store/NotFound";

// The admin bundle (charts, tables) is only downloaded by staff.
const AdminApp = lazy(() => import("@/pages/admin/AdminApp"));

function ScrollToTop() {
  const { pathname } = useLocation();
  useEffect(() => {
    // Braces matter: Chromium's scrollTo returns a Promise, which React would
    // otherwise treat as this effect's cleanup and crash on the next navigation.
    window.scrollTo(0, 0);
  }, [pathname]);
  return null;
}

export default function App() {
  return (
    <BrowserRouter basename={process.env.PUBLIC_URL || "/"}>
      <AuthProvider>
        <CartProvider>
          <ScrollToTop />
          <Routes>
            <Route element={<StoreLayout />}>
              <Route index element={<Home />} />
              <Route path="shop" element={<Catalogue />} />
              <Route path="shop/:category" element={<Catalogue />} />
              <Route path="product/:slug" element={<Product />} />
              <Route path="checkout" element={<Checkout />} />
              <Route path="order-confirmation" element={<OrderConfirmation />} />
              <Route path="track" element={<TrackOrder />} />
              <Route path="login" element={<Login />} />
              <Route path="account" element={<Account />} />
              <Route path="*" element={<NotFound />} />
            </Route>
            <Route path="admin/*" element={<Suspense fallback={<Loading label="Loading dashboard" />}><AdminApp /></Suspense>} />
          </Routes>
          <Toaster position="bottom-right" toastOptions={{ className: "rounded-none" }} />
        </CartProvider>
      </AuthProvider>
    </BrowserRouter>
  );
}
