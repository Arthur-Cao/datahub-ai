/**
 * Governed values a change request may propose, validated with the same rules as the Excel dictionary (non-empty
 * text, a known sensitivity) plus length limits and no control characters. Table sensitivity is derived from the
 * columns (ADR-008): it can be set once for an undocumented table, never changed by a table request.
 */
import { z } from "zod";
import { HttpError } from "../errors.js";
import { SENSITIVITIES } from "../queries/catalog.js";

// eslint-disable-next-line no-control-regex
const CONTROL_CHARS = /[\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f]/;
const text = (max: number) => z.string().trim().min(1, "required").max(max)
  .refine((s) => !CONTROL_CHARS.test(s), "must not contain control characters");

export const columnValues = z.object({
  businessName: text(200),
  businessDefinition: text(2000),
  sensitivity: z.enum(SENSITIVITIES),
}).strict();

export const tableValues = z.object({
  businessName: text(200),
  businessDefinition: text(2000),
  dataDomain: text(100),
  dataOwner: text(200),
  sensitivity: z.enum(SENSITIVITIES).optional(),
}).strict();

export type ColumnValues = z.infer<typeof columnValues>;
export type TableValues = z.infer<typeof tableValues>;
export type GovernedValues = { businessName: string; businessDefinition: string; sensitivity: string;
                               dataDomain?: string; dataOwner?: string };

/** Current governed values of an object, or null if it has no definition yet. */
export type CurrentValues = GovernedValues | null;

/** A proposal that is well-formed but not acceptable (400). */
export class ValuesError extends HttpError {
  constructor(code: string, message: string) {
    super(400, code, message);
  }
}

/** Validate a proposal against the object type and its current values; returns the complete proposed set. */
export function normalizeProposal(objectType: "TABLE" | "COLUMN", raw: unknown, current: CurrentValues): GovernedValues {
  if (objectType === "COLUMN") {
    const v = columnValues.parse(raw);
    return finish(v, current);
  }
  const v = tableValues.parse(raw);
  if (current) {
    if (v.sensitivity !== undefined && v.sensitivity !== current.sensitivity) {
      throw new ValuesError("DERIVED_FIELD", "table sensitivity is derived from its columns and cannot be changed here");
    }
    return finish({ ...v, sensitivity: current.sensitivity }, current);
  }
  if (!v.sensitivity) throw new ValuesError("MISSING_FIELD", "sensitivity is required for an undocumented table");
  return finish({ ...v, sensitivity: v.sensitivity }, current);
}

function finish(v: GovernedValues, current: CurrentValues): GovernedValues {
  if (current && (Object.keys(v) as Array<keyof GovernedValues>).every((k) => v[k] === current[k])) {
    throw new ValuesError("NO_CHANGES", "the proposal does not change any value");
  }
  return v;
}
