import { StrictMode, type ReactNode } from 'react'
import { createRoot } from 'react-dom/client'
import { BrowserRouter } from 'react-router-dom'
import './styles/index.css'
import App from './App'
import { AuthProvider, useAuth } from './context/AuthContext'
import { ToastProvider } from './context/ToastContext'
import { WorkspaceProvider } from './context/WorkspaceContext'
import { ConfirmProvider } from './components/common/Overlays'

/** The workspace is keyed by user so a sign-out/sign-in as someone else starts from a clean, separate state. */
function UserWorkspace({ children }: { children: ReactNode }) {
  const { user, status } = useAuth()
  const id = user ? String(user.id) : 'anon'
  return (
    <WorkspaceProvider key={id} userId={id} enabled={status === 'authenticated'}>
      {children}
    </WorkspaceProvider>
  )
}

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <BrowserRouter>
      <ToastProvider>
        <ConfirmProvider>
          <AuthProvider>
            <UserWorkspace>
              <App />
            </UserWorkspace>
          </AuthProvider>
        </ConfirmProvider>
      </ToastProvider>
    </BrowserRouter>
  </StrictMode>,
)
