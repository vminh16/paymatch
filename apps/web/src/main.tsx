import { QueryCache, QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import App from './App.tsx'
import { ApiError } from './api/http'
import './index.css'
import { clearSession } from './lib/session'
import { startWorker } from './sandbox/view'

// A 401 means core no longer accepts the session (expired, or core restarted): drop it and show sign-in again.
const queryClient = new QueryClient({
  queryCache: new QueryCache({
    onError: (e) => {
      if (e instanceof ApiError && e.status === 401) {
        clearSession()
        location.reload()
      }
    },
  }),
})
// core-worker stand-in: completes jobs, runs Gate checks and settles due payments on a short tick.
startWorker()

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <App />
    </QueryClientProvider>
  </StrictMode>,
)
