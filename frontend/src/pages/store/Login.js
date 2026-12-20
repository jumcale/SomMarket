import { useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { toast } from "sonner";
import { api } from "@/lib/api";
import { DEMO_MODE } from "@/lib/config";
import { useAuth } from "@/context/AuthContext";
import { LOGIN, REGISTER } from "@/constants/testIds";

export default function Login() {
  const [params] = useSearchParams();
  const next = params.get("next") || "/account";
  const navigate = useNavigate();
  const { setUser } = useAuth();
  const [mode, setMode] = useState("login");
  const [form, setForm] = useState({ name: "", email: "", password: "" });
  const [busy, setBusy] = useState(false);
  const set = (key) => (e) => setForm((f) => ({ ...f, [key]: e.target.value }));

  const finish = (user) => {
    setUser(user);
    navigate(["staff", "manager", "admin"].includes(user.role) && next === "/account" ? "/admin" : next);
  };
  const submit = async (e) => {
    e.preventDefault();
    setBusy(true);
    try {
      finish(await api.post(mode === "login" ? "/auth/login" : "/auth/register", form));
    } catch (err) {
      toast.error(err.message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="container-x grid gap-12 py-16 lg:grid-cols-12">
      <div className="lg:col-span-5">
        <p className="label">{mode === "login" ? "Welcome back" : "New here"}</p>
        <h1 className="mt-2 text-4xl font-extrabold">{mode === "login" ? "Sign in" : "Create an account"}</h1>

        {DEMO_MODE && (
          <div data-testid="demo-sessions" className="mt-8 border-2 border-brand p-6">
            <p className="font-semibold">Preview sessions</p>
            <p className="mt-1 text-sm text-muted-foreground">Accounts are disabled in this static preview. Explore as:</p>
            <div className="mt-4 flex flex-wrap gap-3">
              <button type="button" data-testid="demo-customer" className="btn-outline"
                onClick={async () => finish(await api.post("/auth/demo", { role: "customer" }))}>Demo customer</button>
              <button type="button" data-testid="demo-admin" className="btn-primary"
                onClick={async () => finish(await api.post("/auth/demo", { role: "admin" }))}>Store admin dashboard</button>
            </div>
          </div>
        )}

        <form onSubmit={submit} className="mt-8 space-y-4">
          {mode === "register" && (
            <div>
              <label htmlFor="name" className="mb-1 block text-sm font-medium">Full name</label>
              <input id="name" data-testid={REGISTER.nameInput} className="field" required minLength={2}
                value={form.name} onChange={set("name")} autoComplete="name" />
            </div>
          )}
          <div>
            <label htmlFor="email" className="mb-1 block text-sm font-medium">Email</label>
            <input id="email" data-testid={mode === "login" ? LOGIN.emailInput : REGISTER.emailInput} type="email"
              className="field" required value={form.email} onChange={set("email")} autoComplete="email" />
          </div>
          <div>
            <label htmlFor="password" className="mb-1 block text-sm font-medium">Password</label>
            <input id="password" data-testid={mode === "login" ? LOGIN.passwordInput : REGISTER.passwordInput}
              type="password" className="field" required minLength={mode === "register" ? 8 : 1}
              value={form.password} onChange={set("password")}
              autoComplete={mode === "login" ? "current-password" : "new-password"} />
          </div>
          <button type="submit" disabled={busy} className="btn-primary w-full"
            data-testid={mode === "login" ? LOGIN.submitButton : REGISTER.submitButton}>
            {busy ? "Please wait…" : mode === "login" ? "Sign in" : "Create account"}
          </button>
        </form>
        <p className="mt-6 text-sm">
          {mode === "login" ? "No account yet? " : "Already registered? "}
          <button type="button" className="text-brand underline" onClick={() => setMode(mode === "login" ? "register" : "login")}
            data-testid={mode === "login" ? LOGIN.registerLink : REGISTER.loginLink}>
            {mode === "login" ? "Create one" : "Sign in"}
          </button>
        </p>
      </div>
      <div className="hidden border-l border-border pl-12 lg:col-span-6 lg:col-start-7 lg:block">
        <p className="label">Why an account</p>
        <ul className="mt-6 space-y-6">
          {[["Order history", "See every order and its delivery status in one place."],
            ["Faster checkout", "Your details are filled in for you."],
            ["Guest checkout always works", "You never need an account to buy."]].map(([t, b]) => (
            <li key={t}><p className="font-display text-xl font-semibold">{t}</p><p className="text-muted-foreground">{b}</p></li>
          ))}
        </ul>
        <Link to="/shop" className="btn-outline mt-10">Continue shopping</Link>
      </div>
    </div>
  );
}
