/**
 * Propose a change to one table or column (/requests/new?type=COLUMN&object=c.s.t.col), or edit a draft
 * (/requests/:id/edit). The API validates everything again; this form only helps.
 */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { type FormEvent, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router";
import { ApiError, api } from "../api/client";
import { type ChangeRequest, type GovernedValues, type ObjectType, type Sensitivity, SENSITIVITIES } from "../api/types";
import { ErrorMessage, Loading } from "../components/Feedback";

interface Target { objectType: ObjectType; fullName: string; current: GovernedValues | null }

const IDENT = /^[a-z_][a-z0-9_]*$/;

/** Validates the object reference from the URL; returns the containing table's full name. */
export function parseTarget(type: string | null, object: string | null): { objectType: ObjectType; fullName: string; table: string } | null {
  if ((type !== "TABLE" && type !== "COLUMN") || !object) return null;
  const parts = object.split(".");
  if (parts.length !== (type === "TABLE" ? 3 : 4) || !parts.every((p) => IDENT.test(p))) return null;
  return { objectType: type, fullName: object, table: parts.slice(0, 3).join(".") };
}

export function ProposePage() {
  const { id } = useParams();
  const [params] = useSearchParams();
  const editId = id ? Number(id) : null;
  const target = parseTarget(params.get("type"), params.get("object"));

  const existing = useQuery({ queryKey: ["request", editId], queryFn: () => api.request(editId!), enabled: editId !== null });
  const table = useQuery({ queryKey: ["table", target?.table], queryFn: () => api.table(target!.table),
                           enabled: editId === null && target !== null });

  if (editId !== null) {
    if (existing.isPending) return <Loading />;
    if (existing.isError) return <ErrorMessage error={existing.error} />;
    const r = existing.data;
    return <ProposeForm target={{ objectType: r.objectType, fullName: r.fullName, current: r.currentValues }} draft={r} />;
  }
  if (!target) return <ErrorMessage error={new ApiError(400, "INVALID_REQUEST", "Choose a table or column to propose a change for.")} />;
  if (table.isPending) return <Loading />;
  if (table.isError) return <ErrorMessage error={table.error} />;
  const item = target.objectType === "TABLE" ? table.data.table : table.data.columns.find((c) => c.fullName === target.fullName);
  if (!item) return <ErrorMessage error={new ApiError(404, "NOT_FOUND", `${target.fullName} was not found.`)} />;
  if (item.definitionRestricted) {
    return <ErrorMessage error={new ApiError(403, "RESTRICTED_OBJECT", "This column's definition is hidden for your role, so you cannot propose a change to it.")} />;
  }
  const current: GovernedValues | null = item.businessName === null ? null : {
    businessName: item.businessName, businessDefinition: item.businessDefinition, sensitivity: item.sensitivity as Sensitivity,
    ...(target.objectType === "TABLE" ? { dataDomain: item.dataDomain ?? "", dataOwner: item.dataOwner ?? "" } : {}),
  };
  return <ProposeForm target={{ ...target, current }} />;
}

function ProposeForm({ target, draft }: { target: Target; draft?: ChangeRequest }) {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const start = draft?.proposedValues ?? target.current;
  const isTable = target.objectType === "TABLE";
  const sensitivityLocked = isTable && target.current !== null;     // derived from the columns (ADR-008)
  const [values, setValues] = useState({
    businessName: start?.businessName ?? "",
    businessDefinition: start?.businessDefinition ?? "",
    sensitivity: (start?.sensitivity ?? "INTERNAL") as string,
    dataDomain: start?.dataDomain ?? "",
    dataOwner: start?.dataOwner ?? "",
  });
  const [justification, setJustification] = useState(draft?.justification ?? "");
  const set = (key: keyof typeof values) => (e: { target: { value: string } }) => setValues({ ...values, [key]: e.target.value });

  const save = useMutation({
    mutationFn: async (submit: boolean) => {
      const proposed: Record<string, string> = isTable
        ? { businessName: values.businessName, businessDefinition: values.businessDefinition, dataDomain: values.dataDomain,
            dataOwner: values.dataOwner, ...(sensitivityLocked ? {} : { sensitivity: values.sensitivity }) }
        : { businessName: values.businessName, businessDefinition: values.businessDefinition, sensitivity: values.sensitivity };
      if (!draft) {
        return api.createRequest({ objectType: target.objectType, fullName: target.fullName, proposed,
                                   justification: justification || undefined, submit });
      }
      const edited = await api.editRequest(draft.requestId, { version: draft.version, proposed, justification: justification || null });
      return submit ? api.requestAction(draft.requestId, "submit", { version: edited.version }) : edited;
    },
    onSuccess: (r) => {
      queryClient.setQueryData(["request", r.requestId], r);
      void queryClient.invalidateQueries({ queryKey: ["requests"] });
      navigate(`/requests/${r.requestId}`);
    },
  });

  const submit = (e: FormEvent, asSubmit: boolean) => {
    e.preventDefault();
    save.mutate(asSubmit);
  };
  const field = "mt-1 w-full rounded-md border border-slate-300 px-3 py-2 text-sm focus:border-brand-500 focus:outline-none";
  const label = "block text-sm font-medium text-slate-700";

  return (
    <form className="max-w-3xl space-y-5" onSubmit={(e) => submit(e, false)}>
      <header className="space-y-1">
        <h1 className="text-2xl font-semibold tracking-tight">{draft ? `Edit request #${draft.requestId}` : "Propose a change"}</h1>
        <p className="font-mono text-sm text-slate-500">{target.objectType} · {target.fullName}</p>
        {!target.current && <p className="text-sm text-amber-800">This object has no approved definition yet — your proposal will be the first.</p>}
      </header>

      <label className={label}>Business name
        <input className={field} value={values.businessName} onChange={set("businessName")} required maxLength={200} />
      </label>
      <label className={label}>Business definition
        <textarea className={`${field} min-h-28`} value={values.businessDefinition} onChange={set("businessDefinition")}
                  required maxLength={2000} />
      </label>
      {isTable && (
        <div className="grid gap-4 md:grid-cols-2">
          <label className={label}>Data domain
            <input className={field} value={values.dataDomain} onChange={set("dataDomain")} required maxLength={100} />
          </label>
          <label className={label}>Data owner
            <input className={field} value={values.dataOwner} onChange={set("dataOwner")} required maxLength={200} />
          </label>
        </div>
      )}
      <label className={label}>Sensitivity
        <select className={field} value={values.sensitivity} onChange={set("sensitivity")} disabled={sensitivityLocked}>
          {SENSITIVITIES.map((s) => <option key={s} value={s}>{s}</option>)}
        </select>
        {sensitivityLocked && <span className="mt-1 block text-xs text-slate-500">A table's sensitivity is derived from its columns.</span>}
      </label>
      <label className={label}>Justification (optional)
        <textarea className={field} value={justification} onChange={(e) => setJustification(e.target.value)} maxLength={2000} />
      </label>

      {save.isError && <ErrorMessage error={save.error} />}
      <div className="flex gap-3">
        <button type="button" disabled={save.isPending} onClick={(e) => submit(e, true)}
                className="rounded-full bg-brand-700 px-5 py-2 text-sm font-semibold text-white hover:bg-brand-800 disabled:opacity-50">
          Submit for approval
        </button>
        <button type="submit" disabled={save.isPending}
                className="rounded-md border border-slate-300 px-4 py-2 text-sm font-medium text-slate-700 hover:bg-slate-100 disabled:opacity-50">
          Save draft
        </button>
        <Link to={draft ? `/requests/${draft.requestId}` : `/tables/${target.fullName.split(".").slice(0, 3).join(".")}`}
              className="px-2 py-2 text-sm text-slate-600 hover:underline">Cancel</Link>
      </div>
    </form>
  );
}
