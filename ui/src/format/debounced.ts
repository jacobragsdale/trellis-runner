/* A value that waits for its user to pause, for what is asked of the API as they type. */

import { useEffect, useState } from "react";

/** How long a pause is, in milliseconds. */
const pause = 250;

function useDebounced<TValue>(value: TValue): TValue {
  const [settled, setSettled] = useState(value);
  useEffect(() => {
    const timer = setTimeout(() => {
      setSettled(value);
    }, pause);
    return (): void => {
      clearTimeout(timer);
    };
  }, [value]);
  return settled;
}

export { useDebounced };
