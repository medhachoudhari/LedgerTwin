import { lazy } from 'react'
import { Navigate, Route, Routes } from 'react-router-dom'
import { AppShell } from './components/layout/AppShell'
const Dashboard = lazy(() => import('./pages/Dashboard'))
const Contracts = lazy(() => import('./pages/Contracts'))
const ContractDetail = lazy(() => import('./pages/ContractDetail'))
const StatementImport = lazy(() => import('./pages/StatementImport'))
const ShadowLedgerPage = lazy(() => import('./pages/ShadowLedgerPage'))
const Reconciliation = lazy(() => import('./pages/Reconciliation'))
const BalanceTimelinePage = lazy(() => import('./pages/BalanceTimelinePage'))
const DiscrepancyExplorer = lazy(() => import('./pages/DiscrepancyExplorer'))
const AuditReports = lazy(() => import('./pages/AuditReports'))

function Shell() {
  return <AppShell />
}

export default function App() {
  return (
    <Routes>
      <Route element={<Shell />}>
        <Route index element={<Dashboard />} />
        <Route path="contracts" element={<Contracts />} />
        <Route path="contracts/:contractId" element={<ContractDetail />} />
        <Route path="import" element={<StatementImport />} />
        <Route path="shadow-ledger" element={<ShadowLedgerPage />} />
        <Route path="reconciliation" element={<Reconciliation />} />
        <Route path="reconciliation/timeline" element={<BalanceTimelinePage />} />
        <Route path="discrepancies" element={<DiscrepancyExplorer />} />
        <Route path="audit" element={<AuditReports />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Route>
    </Routes>
  )
}
