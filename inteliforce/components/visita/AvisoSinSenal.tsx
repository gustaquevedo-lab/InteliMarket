// components/visita/AvisoSinSenal.tsx — la ficha se armó con lo guardado: dice de cuándo es y qué falta.
import React from 'react';
import { Text } from 'react-native';
import { formatDate, formatTime } from '@/lib/format';
import { useTheme } from '@/hooks/useTheme';

export function AvisoSinSenal({ desde }: { desde?: string }) {
  const { theme } = useTheme();
  if (!desde) return null;
  return (
    <Text style={{ color: theme.warning, fontSize: 14, marginBottom: 12 }}>
      Sin señal: crédito y deuda del {formatDate(desde)} {formatTime(desde)}. Las facturas, los cheques y las compras se ven con señal.
    </Text>
  );
}
