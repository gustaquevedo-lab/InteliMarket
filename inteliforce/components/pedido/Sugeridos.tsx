// components/pedido/Sugeridos.tsx — lo que el cliente lleva casi siempre, listo para agregar con su cantidad habitual.
import React, { useState } from 'react';
import { StyleSheet, Text, TouchableOpacity, View } from 'react-native';
import { Ionicons } from '@expo/vector-icons';
import { Sugerido } from '@/hooks/useCatalogo';
import { useTheme } from '@/hooks/useTheme';
import { formatGS } from '@/lib/format';
import { haptic } from '@/lib/haptics';
import { precioEn } from '@/lib/precios';

interface Props {
  sugeridos: Sugerido[];
  /** Unidades ya cargadas por producto. */
  enPedido: Map<string, number>;
  onAgregar: (s: Sugerido) => void;
}

const VISIBLES = 3;
const dias = (n: number) => (n === 1 ? '1 día' : `${n} días`);

export function Sugeridos({ sugeridos, enPedido, onAgregar }: Props) {
  const { theme, isDark } = useTheme();
  const [todos, setTodos] = useState(false);
  if (sugeridos.length === 0) return null;

  const sobrePrimario = isDark ? '#002109' : '#FFFFFF';
  const agregar = (s: Sugerido) => {
    haptic.medium();
    onAgregar(s);
  };

  return (
    <View style={[styles.caja, { backgroundColor: isDark ? '#0F2A1D' : '#F0FDF4', borderColor: theme.primary }]}>
      <Text style={[styles.titulo, { color: theme.text }]}>Lo que suele llevar</Text>
      <Text style={[styles.detalle, { color: theme.textSecondary }]}>Según sus compras de los últimos 6 meses, con su cantidad habitual</Text>

      {(todos ? sugeridos : sugeridos.slice(0, VISIBLES)).map((s) => {
        const cargadas = enPedido.get(s.producto.id);
        return (
          <View key={s.producto.id} style={[styles.fila, { borderTopColor: theme.border }]}>
            <View style={{ flex: 1 }}>
              <Text style={[styles.nombre, { color: theme.text }]} numberOfLines={2}>{s.producto.nombre}</Text>
              <Text style={[styles.detalle, { color: theme.textSecondary }]}>
                {`En ${s.veces} de ${s.compras} compras · última hace ${dias(s.hace_dias)}`}
              </Text>
              {s.actividad && (
                <Text style={[styles.detalle, { color: isDark ? '#FBBF24' : '#92400E' }]}>Ya usó: {s.actividad}</Text>
              )}
              <Text style={[styles.precio, { color: theme.primary }]}>
                {formatGS(precioEn(s.producto.escala, s.cantidad))} c/u
              </Text>
            </View>
            {cargadas ? (
              <View style={styles.boton} accessibilityLabel={`${cargadas} de ${s.producto.nombre} en el pedido`}>
                <Ionicons name="checkmark-circle" size={18} color={theme.primary} />
                <Text style={[styles.botonTexto, { color: theme.primary }]}>{cargadas}</Text>
              </View>
            ) : (
              <TouchableOpacity
                style={[styles.boton, { backgroundColor: theme.primary }]}
                onPress={() => agregar(s)}
                accessibilityRole="button"
                accessibilityLabel={`Agregar ${s.cantidad} de ${s.producto.nombre}`}
              >
                <Ionicons name="add" size={18} color={sobrePrimario} />
                <Text style={[styles.botonTexto, { color: sobrePrimario }]}>{s.cantidad}</Text>
              </TouchableOpacity>
            )}
          </View>
        );
      })}

      {sugeridos.length > VISIBLES && (
        <TouchableOpacity style={styles.verMas} onPress={() => setTodos(!todos)} accessibilityRole="button">
          <Text style={[styles.botonTexto, { color: theme.primary }]}>
            {todos ? 'Ver menos' : `Ver los ${sugeridos.length}`}
          </Text>
        </TouchableOpacity>
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  caja: { borderWidth: 1, borderRadius: 14, padding: 14, marginBottom: 12 },
  titulo: { fontSize: 17, fontWeight: '700' },
  detalle: { fontSize: 13, marginTop: 2 },
  fila: { flexDirection: 'row', alignItems: 'center', gap: 12, borderTopWidth: 1, marginTop: 10, paddingTop: 10 },
  nombre: { fontSize: 15, fontWeight: '600' },
  precio: { fontSize: 14, fontWeight: '600', marginTop: 2 },
  boton: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'center',
    gap: 4,
    minWidth: 68,
    minHeight: 44,
    paddingHorizontal: 12,
    borderRadius: 10,
  },
  botonTexto: { fontSize: 15, fontWeight: '700' },
  verMas: { minHeight: 44, alignItems: 'center', justifyContent: 'center', marginTop: 4 },
});
