import { useMutation, useQueryClient } from "@tanstack/react-query";
import { type FormEvent, useState } from "react";
import { Navigate, useNavigate, useSearchParams } from "react-router";
import { ApiError, api } from "../api/client";
import { ME_KEY, safeNext, useMe } from "../auth";
import { ErrorMessage } from "../components/Feedback";

export function LoginPage() {
  const [params] = useSearchParams();
  const next = safeNext(params.get("next"));
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const me = useMe();
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");

  const login = useMutation({
    mutationFn: () => api.login(username, password),
    onSuccess: (user) => {
      queryClient.clear();                      // nothing cached for a previous user survives
      queryClient.setQueryData(ME_KEY, user);
      navigate(next, { replace: true });
    },
    onError: () => setPassword(""),
  });

  if (me.data) return <Navigate to={next} replace />;

  const submit = (e: FormEvent) => {
    e.preventDefault();
    login.mutate();
  };

  return (
    <div className="flex min-h-screen flex-col bg-slate-50">
      <div className="bg-brand-700">
        <p className="mx-auto flex h-16 max-w-7xl items-center gap-3 px-6 text-white">
          <span aria-hidden="true"
                className="grid h-9 w-9 place-items-center rounded-full border-2 border-white/80 text-sm font-extrabold">DH</span>
          <span className="text-xl font-extrabold tracking-tight">DataHub <span className="text-accent-400">AI</span></span>
        </p>
      </div>
      <div aria-hidden="true" className="h-1.5 bg-accent-500" />
      <div className="flex flex-1 items-center justify-center px-4">
      <form onSubmit={submit} className="w-full max-w-sm space-y-4 rounded-2xl border border-slate-200 bg-white p-7 shadow-sm">
        <h1 className="text-xl font-bold tracking-tight text-brand-900">Sign in to DataHub <span className="text-brand-600">AI</span></h1>
        <label className="block text-sm">
          <span className="font-medium text-slate-700">Username</span>
          <input value={username} onChange={(e) => setUsername(e.target.value)} autoComplete="username" required
                 autoFocus maxLength={64}
                 className="mt-1 w-full rounded-md border border-slate-300 px-3 py-2 focus:border-brand-500 focus:outline-none" />
        </label>
        <label className="block text-sm">
          <span className="font-medium text-slate-700">Password</span>
          <input type="password" value={password} onChange={(e) => setPassword(e.target.value)}
                 autoComplete="current-password" required maxLength={256}
                 className="mt-1 w-full rounded-md border border-slate-300 px-3 py-2 focus:border-brand-500 focus:outline-none" />
        </label>
        {login.isError && (
          login.error instanceof ApiError && login.error.status === 401
            ? <p role="alert" className="text-sm text-red-700">Invalid username or password.</p>
            : <ErrorMessage error={login.error} />
        )}
        <button type="submit" disabled={login.isPending}
                className="w-full rounded-full bg-brand-700 px-3 py-2 text-sm font-semibold text-white hover:bg-brand-800 disabled:opacity-50">
          {login.isPending ? "Signing in…" : "Sign in"}
        </button>
        <p className="text-xs text-slate-500">
          Demo accounts are the synthetic users in <code>sample_data/users.csv</code>; their initial password is
          <code> DEMO_USER_PASSWORD</code> in your local <code>.env</code>.
        </p>
      </form>
      </div>
    </div>
  );
}
