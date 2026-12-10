import {
  BrowserRouter,
  Routes,
  Route,
  Navigate,
} from 'react-router-dom'
import { LoaderCircle, LogOut, HeartPulse } from 'lucide-react'
import { useAuth } from './hooks/useAuth'
import Login from './pages/Login'
import Chat from './pages/Chat'
import Agent from './pages/Agent'
import type { User, UserRole } from './types/auth'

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

interface WorkspaceProps {
  user: User
  title: string
  signOut: () => Promise<void>
  error: string | null
}

function Workspace({
  user,
  title,
  signOut,
  error,
}: WorkspaceProps) {
  return (
    <main className="min-h-screen bg-slate-50">
      <header className="flex flex-wrap items-center justify-between gap-4 border-b border-slate-200 bg-white px-6 py-4">
        <div className="flex items-center gap-3">
          <HeartPulse size={28} className="text-teal-700" />
          <span className="text-xl font-bold text-slate-900">
            MemberAssist
          </span>
        </div>

        <div className="flex flex-wrap items-center gap-4">
          <span className="rounded-full bg-amber-100 px-3 py-1 text-xs font-semibold text-amber-800">
            Synthetic Data Demo
          </span>

          <button
            onClick={() => {
              void signOut().catch(() => undefined)
            }}
            className="flex items-center gap-2 rounded-lg border border-slate-200 px-4 py-2 text-sm hover:bg-slate-100"
          >
            <LogOut size={16} />
            Sign out
          </button>
        </div>
      </header>

      <section className="mx-auto max-w-5xl p-6">
        <h1 className="text-3xl font-bold text-slate-900">
          {title}
        </h1>

        <p className="mt-2 text-slate-600">
          Welcome, {user.display_name}
        </p>

        <p className="mt-1 text-sm capitalize text-teal-700">
          Role: {user.role}
        </p>

        {user.plan_name && (
          <p className="mt-2 text-sm text-slate-600">
            Plan: {user.plan_name}
          </p>
        )}

        {error && (
          <p role="alert" className="mt-4 text-red-700">
            {error}
          </p>
        )}

        <div className="mt-8 rounded-2xl border border-slate-200 bg-white p-8">
          <h2 className="font-semibold text-slate-800">
            Workspace under development
          </h2>
          <p className="mt-2 text-sm text-slate-500">
            Features will be available as development progresses.
          </p>
        </div>
      </section>
    </main>
  )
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

  function protectedPage(
    roles: UserRole[],
    title: string,
  ) {
    if (!auth.user) {
      return <Navigate to="/login" replace />
    }

    if (!roles.includes(auth.user.role)) {
      return (
        <Navigate
          to={getHomePath(auth.user.role)}
          replace
        />
      )
    }

    if (auth.user.role === 'agent') {
      return (
        <Agent
          key={auth.user.username}
          user={auth.user}
          signOut={auth.signOut}
          error={auth.error}
        />
      )
    }

    return (
      <Workspace
        user={auth.user}
        title={title}
        signOut={auth.signOut}
        error={auth.error}
      />
    )
  }

  return (
    <Routes>
      <Route
        path="/"
        element={
          <Navigate
            to={
              auth.user
                ? getHomePath(auth.user.role)
                : '/login'
            }
            replace
          />
        }
      />

      <Route
        path="/login"
        element={
          auth.user ? (
            <Navigate
              to={getHomePath(auth.user.role)}
              replace
            />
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
          !auth.user ? (
            <Navigate to="/login" replace />
          ) : auth.user.role === 'member' ||
            auth.user.role === 'provider' ? (
            <Chat
              key={auth.user.username}
              user={auth.user}
              signOut={auth.signOut}
              error={auth.error}
            />
          ) : (
            <Navigate
              to={getHomePath(auth.user.role)}
              replace
            />
          )
        }
      />

      <Route
        path="/agent"
        element={protectedPage(
          ['agent'],
          'Agent Workspace',
        )}
      />

      <Route
        path="/admin"
        element={protectedPage(
          ['admin'],
          'Administration Dashboard',
        )}
      />

      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  )
}

export default function App() {
  return (
    <BrowserRouter>
      <AppRoutes />
    </BrowserRouter>
  )
}
