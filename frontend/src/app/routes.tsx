import type { RouteObject } from 'react-router'
import { BagDetailPage } from '../features/inventory/BagDetailPage'
import { InventoryPage } from '../features/inventory/InventoryPage'
import { CoffeeDetailPage } from '../features/library/CoffeeDetailPage'
import { EditCoffeePage } from '../features/library/EditCoffeePage'
import { LibraryPage } from '../features/library/LibraryPage'
import { RegisterCoffeePage } from '../features/library/RegisterCoffeePage'
import { RoasterDetailPage } from '../features/roasters/RoasterDetailPage'
import { RoasterFormPage } from '../features/roasters/RoasterFormPage'
import { RoastersPage } from '../features/roasters/RoastersPage'
import { SearchPage } from '../features/search/SearchPage'
import { WishlistPage } from '../features/wishlist/WishlistPage'
import { NextSteps } from '../features/shelf/NextSteps'
import { ShelfPage } from '../features/shelf/ShelfPage'
import { AccountPage } from '../auth/AccountPage'
import { FeedbackPage } from '../features/feedback/FeedbackPage'
import { AppShell } from './AppShell'
import { NotFound, RouteError } from './RouteStates'

// The Brewing Lab loads on first visit, keeping the main bundle small.
export const routes: RouteObject[] = [
  {
    element: <AppShell />,
    errorElement: <RouteError />,
    children: [
      { path: '/', element: <ShelfPage><NextSteps /></ShelfPage> },
      { path: '/library', element: <LibraryPage /> },
      { path: '/library/new', element: <RegisterCoffeePage /> },
      { path: '/coffees/:coffeeId', element: <CoffeeDetailPage /> },
      { path: '/coffees/:coffeeId/edit', element: <EditCoffeePage /> },
      { path: '/inventory', element: <ShelfPage><InventoryPage /></ShelfPage> },
      { path: '/bags/:bagId', element: <BagDetailPage /> },
      { path: '/roasters', element: <RoastersPage /> },
      { path: '/roasters/new', element: <RoasterFormPage /> },
      { path: '/roasters/:roasterId', element: <RoasterDetailPage /> },
      { path: '/roasters/:roasterId/edit', element: <RoasterFormPage /> },
      { path: '/lab', lazy: () => import('../features/brewing/LabPage').then((m) => ({ Component: m.LabPage })) },
      { path: '/lab/brew', lazy: () => import('../features/brewing/Brew').then((m) => ({ Component: m.StartBrewPage })) },
      { path: '/lab/brews', lazy: () => import('../features/brewing/History').then((m) => ({ Component: m.HistoryPage })) },
      { path: '/lab/brews/:sessionId', lazy: () => import('../features/brewing/Brew').then((m) => ({ Component: m.SessionPage })) },
      { path: '/lab/compare', lazy: () => import('../features/brewing/History').then((m) => ({ Component: m.ComparePage })) },
      { path: '/lab/recipes', lazy: () => import('../features/brewing/Recipes').then((m) => ({ Component: m.RecipesPage })) },
      { path: '/lab/recipes/new', lazy: () => import('../features/brewing/Recipes').then((m) => ({ Component: m.RecipeFormPage })) },
      { path: '/lab/recipes/:recipeId', lazy: () => import('../features/brewing/Recipes').then((m) => ({ Component: m.RecipeDetailPage })) },
      { path: '/lab/recipes/:recipeId/version', lazy: () => import('../features/brewing/Recipes').then((m) => ({ Component: m.RecipeFormPage })) },
      { path: '/lab/experiments', lazy: () => import('../features/brewing/Experiments').then((m) => ({ Component: m.ExperimentsPage })) },
      { path: '/lab/experiments/new', lazy: () => import('../features/brewing/Experiments').then((m) => ({ Component: m.NewExperimentPage })) },
      { path: '/lab/experiments/:experimentId', lazy: () => import('../features/brewing/Experiments').then((m) => ({ Component: m.ExperimentPage })) },
      { path: '/lab/recommend', lazy: () => import('../features/brewing/Recommend').then((m) => ({ Component: m.RecommendPage })) },
      { path: '/lab/mobile', lazy: () => import('../features/sync/SyncPages').then((m) => ({ Component: m.MobileBrewsPage })) },
      { path: '/lab/imported', lazy: () => import('../features/sync/SyncPages').then((m) => ({ Component: m.ImportedHistoryPage })) },
      { path: '/lab/import', lazy: () => import('../features/sync/SyncPages').then((m) => ({ Component: m.ImportPage })) },
      { path: '/lab/equipment', lazy: () => import('../features/brewing/EquipmentPage').then((m) => ({ Component: m.EquipmentPage })) },
      { path: '/journal', lazy: () => import('../features/sensory/Journal').then((m) => ({ Component: m.JournalPage })) },
      { path: '/journal/new', lazy: () => import('../features/sensory/Journal').then((m) => ({ Component: m.TastingFormPage })) },
      { path: '/journal/tastings/:tastingId', lazy: () => import('../features/sensory/Journal').then((m) => ({ Component: m.TastingPage })) },
      { path: '/journal/tastings/:tastingId/edit', lazy: () => import('../features/sensory/Journal').then((m) => ({ Component: m.TastingFormPage })) },
      { path: '/journal/cupping', lazy: () => import('../features/sensory/Cupping').then((m) => ({ Component: m.CuppingListPage })) },
      { path: '/journal/cupping/new', lazy: () => import('../features/sensory/Cupping').then((m) => ({ Component: m.NewCuppingPage })) },
      { path: '/journal/cupping/:sessionId', lazy: () => import('../features/sensory/Cupping').then((m) => ({ Component: m.CuppingPage })) },
      { path: '/journal/compare', lazy: () => import('../features/sensory/Compare').then((m) => ({ Component: m.SensoryComparePage })) },
      { path: '/explore', lazy: () => import('../features/sensory/Explore').then((m) => ({ Component: m.VisitsPage })) },
      { path: '/explore/new', lazy: () => import('../features/sensory/Explore').then((m) => ({ Component: m.VisitFormPage })) },
      { path: '/explore/:visitId', lazy: () => import('../features/sensory/Explore').then((m) => ({ Component: m.VisitPage })) },
      { path: '/explore/:visitId/edit', lazy: () => import('../features/sensory/Explore').then((m) => ({ Component: m.VisitFormPage })) },
      { path: '/intelligence', lazy: () => import('../features/intelligence/Pages').then((m) => ({ Component: m.IntelOverviewPage })) },
      { path: '/intelligence/taste', lazy: () => import('../features/intelligence/Pages').then((m) => ({ Component: m.TastePage })) },
      { path: '/intelligence/recommendations', lazy: () => import('../features/intelligence/Pages').then((m) => ({ Component: m.RecommendationsPage })) },
      { path: '/intelligence/brewing', lazy: () => import('../features/intelligence/Pages').then((m) => ({ Component: m.BrewingIntelPage })) },
      { path: '/intelligence/spending', lazy: () => import('../features/intelligence/Pages').then((m) => ({ Component: m.SpendingPage })) },
      { path: '/intelligence/inventory', lazy: () => import('../features/intelligence/Pages').then((m) => ({ Component: m.StockIntelPage })) },
      { path: '/intelligence/exploration', lazy: () => import('../features/intelligence/Pages').then((m) => ({ Component: m.ExplorationIntelPage })) },
      { path: '/wishlist', element: <WishlistPage /> },
      { path: '/search', element: <SearchPage /> },
      { path: '/account', element: <AccountPage /> },
      { path: '/feedback', element: <FeedbackPage /> },
      { path: '*', element: <NotFound /> },
      // The shell reads the matched pattern, so it agrees with the router about any spelling of a URL.
    ].map((route) => ({ ...route, handle: { path: route.path } })),
  },
]
