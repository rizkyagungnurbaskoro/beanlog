import '@fontsource-variable/instrument-sans'
import '@fontsource-variable/source-serif-4'
import '@fontsource/instrument-serif/400.css'
import './styles/tokens.css'
import './styles/base.css'
import './styles/components.css'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { RouterProvider } from 'react-router'
import { ApiError } from './api/client'
import { router } from './app/router'
import { applyTheme, readStoredTheme } from './app/theme'
import { AuthProvider } from './auth/AuthProvider'
import { ToastProvider } from './components/Toast'

// Before the first render, so the app never appears in the wrong scheme.
applyTheme(readStoredTheme(), document.documentElement)

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 15_000,
      // Reads may retry on transient failures; never on 4xx (a 401 is handled by the client).
      retry: (count, error) => error instanceof ApiError && error.retryable && count < 2,
    },
    mutations: { retry: false },
  },
})

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <ToastProvider>
        <AuthProvider>
          <RouterProvider router={router} />
        </AuthProvider>
      </ToastProvider>
    </QueryClientProvider>
  </StrictMode>,
)
