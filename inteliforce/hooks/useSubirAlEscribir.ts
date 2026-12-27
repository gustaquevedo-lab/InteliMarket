// hooks/useSubirAlEscribir.ts — al tocar la cantidad, sube la tarjeta para que el teclado no la tape.
import { useCallback, useEffect, useRef } from 'react';
import { FlashListRef } from '@shopify/flash-list';

export function useSubirAlEscribir<T>() {
  const lista = useRef<FlashListRef<T>>(null);
  const espera = useRef<ReturnType<typeof setTimeout> | null>(null);
  const cancelar = () => {
    if (espera.current) clearTimeout(espera.current);
  };
  useEffect(() => cancelar, []);

  // Espera a que termine de abrirse el teclado: recién ahí la lista tiene lugar para subir.
  const subir = useCallback((index: number) => {
    cancelar();
    espera.current = setTimeout(() => lista.current?.scrollToIndex({ index, animated: true, viewPosition: 0 }), 350);
  }, []);
  return { lista, subir };
}
