import { lazy, Suspense } from 'react'
import { Navigate, Route, Routes } from 'react-router-dom'
import { AppShell } from './components/layout/AppShell'
import { FullScreenLoader, PublicOnly, RequireAuth } from './components/layout/AuthGuards'

const Landing = lazy(() => import('./pages/landing/Landing'))
const Login = lazy(() => import('./pages/auth/Login'))
const Register = lazy(() => import('./pages/auth/Register'))
const ForgotPassword = lazy(() => import('./pages/auth/ForgotPassword'))
const Dashboard = lazy(() => import('./pages/Dashboard'))
const Contracts = lazy(() => import('./pages/Contracts'))
const ContractDetail = lazy(() => import('./pages/ContractDetail'))
const StatementImport = lazy(() => import('./pages/StatementImport'))
const ShadowLedgerPage = lazy(() => import('./pages/ShadowLedgerPage'))
const Reconciliation = lazy(() => import('./pages/Reconciliation'))
const BalanceTimelinePage = lazy(() => import('./pages/BalanceTimelinePage'))
const DiscrepancyExplorer = lazy(() => import('./pages/DiscrepancyExplorer'))
const AuditReports = lazy(() => import('./pages/AuditReports'))
const FloatingRate = lazy(() => import('./pages/FloatingRate'))
const BorrowerMode = lazy(() => import('./pages/BorrowerMode'))
const RuleWorkbench = lazy(() => import('./pages/RuleWorkbench'))
const CoLending = lazy(() => import('./pages/CoLending'))
const SettingsPage = lazy(() => import('./pages/Settings'))

export default function App() {
  return (
    <Suspense fallback={<FullScreenLoader />}>
      <Routes>
        {/* Public */}
        <Route path="/" element={<Landing />} />
        <Route path="/login" element={<PublicOnly><Login /></PublicOnly>} />
        <Route path="/register" element={<PublicOnly><Register /></PublicOnly>} />
        <Route path="/forgot-password" element={<PublicOnly><ForgotPassword /></PublicOnly>} />

        {/* Protected application */}
        <Route element={<RequireAuth />}>
          <Route element={<AppShell />}>
            <Route path="dashboard" element={<Dashboard />} />
            <Route path="contracts" element={<Contracts />} />
            <Route path="contracts/:contractId" element={<ContractDetail />} />
            <Route path="import" element={<StatementImport />} />
            <Route path="shadow-ledger" element={<ShadowLedgerPage />} />
            <Route path="reconciliation" element={<Reconciliation />} />
            <Route path="reconciliation/timeline" element={<BalanceTimelinePage />} />
            <Route path="discrepancies" element={<DiscrepancyExplorer />} />
            <Route path="audit" element={<AuditReports />} />
            <Route path="floating-rate" element={<FloatingRate />} />
            <Route path="borrower" element={<BorrowerMode />} />
            <Route path="rules" element={<RuleWorkbench />} />
            <Route path="colending" element={<CoLending />} />
            <Route path="settings" element={<SettingsPage />} />
          </Route>
        </Route>
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </Suspense>
  )
}
