import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { RouterProvider, createBrowserRouter } from 'react-router-dom'
import { AuthProvider } from './AuthContext.jsx'
import { routes } from './App.jsx'
import { applyTheme, getTheme } from './theme.js'
import './styles.css'

// The saved theme goes on <html> before anything renders, so the page never flashes
// the other one (theme.js; the tokens are in styles.css).
applyTheme(getTheme())

// A data router rather than <BrowserRouter>: only this mode honors `viewTransition` on
// links and navigations, which is what animates the list sliding aside for the event
// panel, the sort switch, and moving between pages (motion.js, styles.css).
const router = createBrowserRouter(routes)

createRoot(document.getElementById('root')).render(
  <StrictMode>
    <AuthProvider>
      <RouterProvider router={router} />
    </AuthProvider>
  </StrictMode>,
)
