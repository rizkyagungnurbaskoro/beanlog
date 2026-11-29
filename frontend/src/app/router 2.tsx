import { createBrowserRouter } from 'react-router'
import { BagDetailPage } from '../features/inventory/BagDetailPage'
import { InventoryPage } from '../features/inventory/InventoryPage'
import { CoffeeDetailPage } from '../features/library/CoffeeDetailPage'
import { EditCoffeePage } from '../features/library/EditCoffeePage'
import { LibraryPage } from '../features/library/LibraryPage'
import { RegisterCoffeePage } from '../features/library/RegisterCoffeePage'
import { OverviewPage } from '../features/overview/OverviewPage'
import { RoasterDetailPage } from '../features/roasters/RoasterDetailPage'
import { RoasterFormPage } from '../features/roasters/RoasterFormPage'
import { RoastersPage } from '../features/roasters/RoastersPage'
import { SearchPage } from '../features/search/SearchPage'
import { WishlistPage } from '../features/wishlist/WishlistPage'
import { AppShell } from './AppShell'
import { NotFound, RouteError } from './RouteStates'

export const router = createBrowserRouter([
  {
    element: <AppShell />,
    errorElement: <RouteError />,
    children: [
      { path: '/', element: <OverviewPage /> },
      { path: '/library', element: <LibraryPage /> },
      { path: '/library/new', element: <RegisterCoffeePage /> },
      { path: '/coffees/:coffeeId', element: <CoffeeDetailPage /> },
      { path: '/coffees/:coffeeId/edit', element: <EditCoffeePage /> },
      { path: '/inventory', element: <InventoryPage /> },
      { path: '/bags/:bagId', element: <BagDetailPage /> },
      { path: '/roasters', element: <RoastersPage /> },
      { path: '/roasters/new', element: <RoasterFormPage /> },
      { path: '/roasters/:roasterId', element: <RoasterDetailPage /> },
      { path: '/roasters/:roasterId/edit', element: <RoasterFormPage /> },
      { path: '/wishlist', element: <WishlistPage /> },
      { path: '/search', element: <SearchPage /> },
      { path: '*', element: <NotFound /> },
    ],
  },
])
