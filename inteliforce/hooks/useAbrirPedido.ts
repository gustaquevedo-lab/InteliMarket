// hooks/useAbrirPedido.ts — única puerta para armar un pedido fuera de la visita: nunca queda a nombre de otro cliente.
import { useCallback } from 'react';
import { Alert } from 'react-native';
import { useRouter } from 'expo-router';
import { ProductoCliente } from './useCatalogo';
import { useAttendanceGuard } from './useAttendanceGuard';
import { TipoPedido, useVisit } from './useVisit';

export function useAbrirPedido() {
  const router = useRouter();
  const { guardAction } = useAttendanceGuard();

  return useCallback(
    (customerId: string, nombre: string, lineas: { producto: ProductoCliente; cantidad: number }[] = [], tipo: Exclude<TipoPedido, 'visita'> = 'pedido') =>
      guardAction(() => {
        const v = useVisit.getState();
        const abrir = () => {
          // Con la visita de este cliente abierta, el pedido va dentro de ella.
          const sigue = v.customerId === customerId && (v.tipo === tipo || (v.tipo === 'visita' && tipo === 'pedido'));
          if (!sigue) v.startVisit(`${tipo}_${Date.now()}`, customerId, nombre, tipo);
          const { cart, addToCart } = useVisit.getState();
          lineas
            .filter((l) => !cart.some((i) => i.productId === l.producto.id))
            .forEach((l) => addToCart(l.producto, l.cantidad));
          router.push('/(vendedor)/pedido');
        };

        if (v.tipo === 'visita' && v.customerId && (v.customerId !== customerId || tipo === 'simulacion')) {
          Alert.alert('Visita abierta', `Primero cerrá la visita en ${v.customerName}.`, [
            { text: 'Ahora no', style: 'cancel' },
            {
              text: 'Ir a la visita',
              onPress: () =>
                router.push({ pathname: '/(vendedor)/visita/[id]', params: { id: v.customerId!, razon_social: v.customerName! } }),
            },
          ]);
        } else if (v.tipo === 'pedido' && v.cart.length > 0 && (v.customerId !== customerId || tipo !== 'pedido')) {
          Alert.alert('Pedido sin confirmar', `Hay un pedido cargado para ${v.customerName} que no se envió.`, [
            { text: 'Volver', style: 'cancel' },
            { text: 'Descartarlo', style: 'destructive', onPress: abrir },
          ]);
        } else abrir();
      }),
    [guardAction, router]
  );
}
