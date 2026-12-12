import { BrowserRouter, Routes, Route, Navigate, useLocation } from 'react-router-dom'
import { AnimatePresence, MotionConfig, motion } from 'motion/react'
import { useAuth } from './hooks/useAuth'
import Login from './pages/Login'
import { lazy, Suspense } from 'react'
import Backdrop from './components/ui/Backdrop'
import { LogoMark } from './components/ui/Logo'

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

/** Full-screen brand loader: the mark with a radar ring and a scanning bar. */
function Splash({ label }: { label: string }) {
  return (
    <main
      role="status"
      className="relative z-10 flex min-h-screen flex-col items-center justify-center gap-6"
    >
      <div className="relative">
        <span className="absolute inset-0 animate-pulse-ring rounded-[30%] border border-tide-300/60" />
        <LogoMark size={64} />
      </div>
      <div className="h-[3px] w-44 overflow-hidden rounded-full bg-white/[0.06]">
        <div className="h-full w-1/3 animate-scan rounded-full bg-gradient-to-r from-transparent via-tide-300 to-transparent" />
      </div>
      <p className="eyebrow">{label}</p>
    </main>
  )
}

function AppRoutes() {
  const auth = useAuth()
  const location = useLocation()

  if (auth.loading) {
    return <Splash label="Checking your session" />
  }

  const user = auth.user

  const home = user ? getHomePath(user.role) : '/login'

  return (
    <AnimatePresence mode="wait">
      <motion.div
        key={location.pathname}
        className="relative z-10"
        initial={{ opacity: 0, y: 14 }}
        animate={{ opacity: 1, y: 0 }}
        exit={{ opacity: 0, y: -10 }}
        transition={{ duration: 0.45, ease: [0.16, 1, 0.3, 1] }}
      >
        <Routes location={location}>
          <Route path="/" element={<Navigate to={home} replace />} />

          <Route
            path="/login"
            element={
              user ? (
                <Navigate to={home} replace />
              ) : (
                <Login signIn={auth.signIn} error={auth.error} />
              )
            }
          />

          <Route
            path="/chat"
            element={
              user && (user.role === 'member' || user.role === 'provider') ? (
                <Chat key={user.username} user={user} signOut={auth.signOut} error={auth.error} />
              ) : (
                <Navigate to={home} replace />
              )
            }
          />

          <Route
            path="/agent"
            element={
              user && user.role === 'agent' ? (
                <Agent key={user.username} user={user} signOut={auth.signOut} error={auth.error} />
              ) : (
                <Navigate to={home} replace />
              )
            }
          />

          <Route
            path="/admin"
            element={
              user && user.role === 'admin' ? (
                <Admin key={user.username} user={user} signOut={auth.signOut} error={auth.error} />
              ) : (
                <Navigate to={home} replace />
              )
            }
          />

          <Route path="*" element={<Navigate to={home} replace />} />
        </Routes>
      </motion.div>
    </AnimatePresence>
  )
}

export default function App() {
  return (
    <MotionConfig reducedMotion="user">
      <Backdrop />
      <BrowserRouter>
        <Suspense fallback={<Splash label="Loading your workspace" />}>
          <AppRoutes />
        </Suspense>
      </BrowserRouter>
    </MotionConfig>
  )
}
