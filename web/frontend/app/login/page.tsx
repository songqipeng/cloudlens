"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { Brand, ThemeSwitch } from "@/components/layout/identity";
import { Eye, EyeOff } from "lucide-react";
import { getCurrentUser } from "@/lib/auth";
import { useAuth } from "@/contexts/auth-context";
import { useLocale } from "@/contexts/locale-context";

export default function LoginPage() {
  const router = useRouter();
  const { login } = useAuth();
  const { locale } = useLocale();
  const copy =
    locale === "zh"
      ? {
          user: "用户名",
          password: "密码",
          userPlaceholder: "请输入用户名",
          submit: "登录",
          loading: "登录中…",
          required: "请填写用户名和密码",
        }
      : {
          user: "Username",
          password: "Password",
          userPlaceholder: "Enter username",
          submit: "Sign in",
          loading: "Signing in…",
          required: "Enter username and password",
        };
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError("");
    setLoading(true);

    if (!username.trim() || !password.trim()) {
      setError(copy.required);
      setLoading(false);
      return;
    }

    const success = login(username, password);

    const redirectPath =
      typeof window !== "undefined"
        ? new URLSearchParams(window.location.search).get("redirect") || "/"
        : "/";
    const authed = await success;

    if (authed) {
      router.push(
        getCurrentUser()?.role === "admin" ? redirectPath : "/enterprise",
      );
      router.refresh();
    } else {
      setError(
        locale === "zh"
          ? "用户名或密码不正确"
          : "Incorrect username or password",
      );
      setLoading(false);
    }
  };

  const zh = locale === "zh";
  return (
    <main className="cl-login">
      <div className="cl-cover">
        <Brand />
        <div>
          <p className="text-sm tracking-widest text-blue-200 mb-5">
            CLOUD FINOPS
          </p>
          <h1>{zh ? "云成本管理与决策" : "Cloud cost management"}</h1>
          <p className="mt-5 text-blue-100">
            {zh
              ? "追踪资源成本，核对每笔付款，验证降本成效。"
              : "Trace usage, reconcile payments and verify savings."}
          </p>
        </div>
        <svg viewBox="0 0 600 175" aria-hidden>
          {Array.from({ length: 13 }, (_, i) => (
            <path
              key={i}
              d={`M0 ${158 - i * 4} Q 140 ${10 + i * 14}, 270 ${86 + i * 6} T600 ${16 + i * 7}`}
              fill="none"
              stroke={i === 0 ? "#5eead4" : "#60a5fa"}
              opacity={1 - i * 0.064}
              strokeWidth={i === 0 ? 3 : 1.3}
            />
          ))}
        </svg>
      </div>
      <div className="absolute top-5 right-6">
        <ThemeSwitch zh={zh} />
      </div>
      <form onSubmit={handleSubmit} className="space-y-5">
        <h2 className="text-2xl font-semibold mb-8">
          {zh ? "登录工作台" : "Sign in to CloudLens"}
        </h2>
        <label>
          {copy.user}
          <input
            type="text"
            autoComplete="username"
            placeholder={copy.userPlaceholder}
            disabled={loading}
            value={username}
            onChange={(e) => setUsername(e.target.value)}
          />
        </label>
        <div className="relative">
          <label>
            {copy.password}
            <input
              type={showPassword ? "text" : "password"}
              autoComplete="current-password"
              placeholder="••••••••••••"
              disabled={loading}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
            />
          </label>
          <button
            type="button"
            className="absolute right-4 bottom-3 text-muted-foreground"
            aria-pressed={showPassword}
            aria-label={zh ? "显示密码" : "Show password"}
            onClick={() => setShowPassword(!showPassword)}
          >
            {showPassword ? <EyeOff size={19} /> : <Eye size={19} />}
          </button>
        </div>
        {error && (
          <p role="alert" className="text-destructive">
            {error}
          </p>
        )}
        <button
          disabled={loading}
          className="w-full py-3 bg-primary text-primary-foreground rounded-lg font-semibold"
        >
          {loading ? copy.loading : copy.submit}
        </button>
      </form>
    </main>
  );
}
