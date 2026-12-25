import { Link, Navigate, NavLink, Route, Routes, useLocation, useNavigate } from "react-router";
import { post } from "./api";
import { useAuth } from "./auth";
import { BookingPage } from "./pages/BookingPage";
import { BookingsPage } from "./pages/BookingsPage";
import { CheckoutPage } from "./pages/CheckoutPage";
import { DashboardPage } from "./pages/DashboardPage";
import { EventsPage } from "./pages/EventsPage";
import { LoginPage } from "./pages/LoginPage";
import { SeatMapPage } from "./pages/SeatMapPage";

export function App() {
  const { user, setUser } = useAuth();
  const location = useLocation();
  const navigate = useNavigate();

  const signOut = async () => {
    await post("/auth/logout").catch(() => {});
    setUser(null);
    void navigate("/login");
  };

  return (
    <>
      <a className="skip" href="#main">
        Skip to the content
      </a>
      <header className="top">
        <Link to="/" className="brand">
          Marigold
        </Link>
        {user && (
          <nav aria-label="Main">
            <NavLink to="/" end>
              Events
            </NavLink>
            {user.role === "customer" && <NavLink to="/bookings">My bookings</NavLink>}
            <button onClick={() => void signOut()} title={user.email}>
              Sign out
            </button>
          </nav>
        )}
      </header>
      <main id="main" tabIndex={-1}>
        {!user ? (
          <Routes>
            <Route path="/login" element={<LoginPage />} />
            <Route
              path="*"
              element={<Navigate to="/login" replace state={{ from: location.pathname + location.search }} />}
            />
          </Routes>
        ) : (
          <Routes>
            <Route path="/" element={<EventsPage />} />
            <Route path="/login" element={<LoginPage />} />
            <Route path="/events/:id" element={<SeatMapPage />} />
            <Route path="/checkout/:reference" element={<CheckoutPage />} />
            <Route path="/bookings" element={<BookingsPage />} />
            <Route path="/bookings/:reference" element={<BookingPage />} />
            <Route path="/organizer/events/:id" element={<DashboardPage />} />
            <Route
              path="*"
              element={
                <div className="state">
                  <h1>There is no such page</h1>
                  <Link className="button" to="/">
                    See the events
                  </Link>
                </div>
              }
            />
          </Routes>
        )}
      </main>
    </>
  );
}
