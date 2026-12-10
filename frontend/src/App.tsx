import {
  BrowserRouter,
  Routes,
  Route,
  Navigate,
} from 'react-router-dom'
import { LoaderCircle } from 'lucide-react'
import { useAuth } from './hooks/useAuth'
import Login from './pages/Login'
import { lazy, Suspense } from 'react'

const Chat = lazy(() => import('./pages/Chat'))
const Agent = lazy(() => import('./pages/Agent'))
const Admin = lazy(() => import('./pages/Admin'))
import type { UserRole } from './types/auth'

function getHomePath(role: UserRole): string {
  switch (role) {
    case 'admin':
      return '/admin'
    case 'agent':
      return '/agent'
    default:
      return '/chat'
  }
}

function AppRoutes() {
  const auth = useAuth()

  if (auth.loading) {
    return (
      <main
        role="status"
        className="flex min-h-screen flex-col items-center justify-center gap-4 bg-slate-50"
      >
        <LoaderCircle
          size={36}
          className="animate-spin text-teal-700"
        />

        <p className="text-sm text-slate-600">
          Checking your session...
        </p>
      </main>
    )
  }

  const user = auth.user

  const home = user
    ? getHomePath(user.role)
    : '/login'

  return (
    <Routes>

      <Route
        path="/"
        element={<Navigate to={home} replace />}
      />

      <Route
        path="/login"
        element={
          user ? (
            <Navigate to={home} replace />
          ) : (
            <Login
              signIn={auth.signIn}
              error={auth.error}
            />
          )
        }
      />

      <Route
        path="/chat"
        element={
          user &&
          (user.role === 'member' || user.role === 'provider') ? (
            <Chat
              key={user.username}
              user={user}
              signOut={auth.signOut}
              error={auth.error}
            />
          ) : (
            <Navigate to={home} replace />
          )
        }
      />

      <Route
        path="/agent"
        element={
          user && user.role === 'agent' ? (
            <Agent
              key={user.username}
              user={user}
              signOut={auth.signOut}
              error={auth.error}
            />
          ) : (
            <Navigate to={home} replace />
          )
        }
      />

      <Route
        path="/admin"
        element={
          user && user.role === 'admin' ? (
            <Admin
              key={user.username}
              user={user}
              signOut={auth.signOut}
              error={auth.error}
            />
          ) : (
            <Navigate to={home} replace />
          )
        }
      />

      <Route
        path="*"
        element={<Navigate to={home} replace />}
      />

    </Routes>
  )
}

export default function App() {
  return (
    <BrowserRouter>
      <Suspense
        fallback={
          <main
            role="status"
            className="flex min-h-screen flex-col items-center justify-center gap-4 bg-slate-50"
          >
            <LoaderCircle
              size={36}
              className="animate-spin text-teal-700"
            />
            <p className="text-sm text-slate-600">
              Loading your workspace...
            </p>
          </main>
        }
      >
        <AppRoutes />
      </Suspense>
    </BrowserRouter>
  )
}
