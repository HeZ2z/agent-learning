import { useEffect, useState } from "react";
import { parseHashRoute, type Route } from "./routes";

export function useHashRoute(): Route {
  const [route, setRoute] = useState<Route>(() =>
    parseHashRoute(window.location.hash),
  );

  useEffect(() => {
    const handleHashChange = () => {
      setRoute(parseHashRoute(window.location.hash));
    };

    handleHashChange();
    window.addEventListener("hashchange", handleHashChange);

    return () => {
      window.removeEventListener("hashchange", handleHashChange);
    };
  }, []);

  return route;
}
