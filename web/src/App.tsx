import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import Login from "./pages/Login";
import Queue from "./pages/Queue";
import AlertDetail from "./pages/AlertDetail";

function RequireAuth({ children }: { children: JSX.Element }) {
  const token = localStorage.getItem("hitl_token");
  if (!token) return <Navigate to="/login" replace />;
  return children;
}

export default function App() {
  return (
    <BrowserRouter>
      <Routes>
        <Route path="/login" element={<Login />} />
        <Route
          path="/queue"
          element={
            <RequireAuth>
              <Queue />
            </RequireAuth>
          }
        />
        <Route
          path="/alerts/:id"
          element={
            <RequireAuth>
              <AlertDetail />
            </RequireAuth>
          }
        />
        <Route path="*" element={<Navigate to="/queue" replace />} />
      </Routes>
    </BrowserRouter>
  );
}
