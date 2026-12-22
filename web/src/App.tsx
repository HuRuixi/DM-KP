import { Route, Routes } from 'react-router-dom'
import { Layout } from './components/Layout'
import CardsPage from './pages/CardsPage'
import LobbyPage from './pages/LobbyPage'
import NewSessionPage from './pages/NewSessionPage'
import SettingsPage from './pages/SettingsPage'
import StudioPage from './pages/studio'
import TabletopPage from './pages/TabletopPage'

export default function App() {
  return (
    <Routes>
      <Route
        path="/"
        element={
          <Layout>
            <LobbyPage />
          </Layout>
        }
      />
      <Route
        path="/new"
        element={
          <Layout>
            <NewSessionPage />
          </Layout>
        }
      />
      <Route
        path="/play/:id"
        element={
          <Layout tabletop>
            <TabletopPage />
          </Layout>
        }
      />
      <Route
        path="/cards"
        element={
          <Layout>
            <CardsPage />
          </Layout>
        }
      />
      <Route
        path="/characters"
        element={
          <Layout>
            <CardsPage />
          </Layout>
        }
      />
      <Route
        path="/settings"
        element={
          <Layout>
            <SettingsPage />
          </Layout>
        }
      />
      <Route
        path="/studio/*"
        element={
          <Layout>
            <StudioPage />
          </Layout>
        }
      />
    </Routes>
  )
}
