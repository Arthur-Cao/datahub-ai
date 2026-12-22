import { Link, Route, Routes } from "react-router";
import { RequireAuth } from "./auth";
import { Layout } from "./components/Layout";
import { CatalogPage } from "./pages/CatalogPage";
import { LoginPage } from "./pages/LoginPage";
import { OverviewPage } from "./pages/OverviewPage";
import { TablePage } from "./pages/TablePage";

export function App() {
  return (
    <Routes>
      <Route path="login" element={<LoginPage />} />
      <Route element={<RequireAuth><Layout /></RequireAuth>}>
        <Route index element={<CatalogPage />} />
        <Route path="overview" element={<OverviewPage />} />
        <Route path="tables/:fullName" element={<TablePage />} />
        <Route path="*" element={
          <div className="space-y-2">
            <h1 className="text-xl font-semibold">Page not found</h1>
            <Link to="/" className="text-sm font-medium text-indigo-600 hover:underline">Back to the catalog</Link>
          </div>
        } />
      </Route>
    </Routes>
  );
}
