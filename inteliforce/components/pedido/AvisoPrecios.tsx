// components/pedido/AvisoPrecios.tsx — de cuándo son los precios, solo cuando el vendedor tiene que saberlo.
import React from 'react';
import { Text } from 'react-native';
import { mensajeDe } from '@/lib/api';
import { formatDate, formatTime } from '@/lib/format';
import { useTheme } from '@/hooks/useTheme';

interface AvisoPreciosProps {
  generado?: string;
  clienteDesconocido: boolean;
  error: unknown;
}

const VIEJO_MS = 12 * 3600 * 1000;

export function AvisoPrecios({ generado, clienteDesconocido, error }: AvisoPreciosProps) {
  const { theme } = useTheme();
  const texto = error
    ? `No se pudo bajar el catálogo: ${mensajeDe(error)}. Hace falta señal la primera vez.`
    : clienteDesconocido
    ? 'Este cliente no está en tus rutas: se muestra la lista general y el total lo confirma el sistema.'
    : generado && Date.now() - Date.parse(generado) > VIEJO_MS
    ? `Precios y stock del ${formatDate(generado)} ${formatTime(generado)}. Conectate para actualizarlos.`
    : null;
  if (!texto) return null;
  return <Text style={{ color: theme.warning, fontSize: 14, paddingHorizontal: 16, paddingTop: 10 }}>{texto}</Text>;
}
