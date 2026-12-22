export interface PaginationProps {
  page: number;
  pageSize: number;
  total: number;
  totalCapped: boolean;
  onPageChange: (page: number) => void;
}

export function formatTotal(total: number, capped: boolean): string {
  return `${total.toLocaleString("en-US")}${capped ? "+" : ""} result${total === 1 && !capped ? "" : "s"}`;
}

export function Pagination({ page, pageSize, total, totalCapped, onPageChange }: PaginationProps) {
  const pages = Math.max(1, Math.ceil(total / pageSize));
  const button = "rounded-md border border-slate-300 bg-white px-3 py-1.5 text-sm font-medium " +
                 "hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-40";
  return (
    <nav className="flex items-center justify-between gap-4" aria-label="Pagination">
      <p className="text-sm text-slate-600">
        Page {page} of {pages.toLocaleString("en-US")}{totalCapped ? "+" : ""}
      </p>
      <div className="flex gap-2">
        <button type="button" className={button} disabled={page <= 1} onClick={() => onPageChange(page - 1)}>
          Previous
        </button>
        <button type="button" className={button} disabled={page >= pages} onClick={() => onPageChange(page + 1)}>
          Next
        </button>
      </div>
    </nav>
  );
}
