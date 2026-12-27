// components/pedido/Cantidad.tsx — botones de a uno y campo para escribir la cantidad.
import React, { useEffect, useState } from 'react';
import { View, TextInput, StyleSheet, TouchableOpacity } from 'react-native';
import { Ionicons } from '@expo/vector-icons';
import { useTheme } from '@/hooks/useTheme';
import { haptic } from '@/lib/haptics';

interface CantidadProps {
  nombre: string;
  cantidad: number;
  onChange: (cantidad: number) => void;
  onFocus?: () => void;
}

export function Cantidad({ nombre, cantidad, onChange, onFocus }: CantidadProps) {
  const { theme, isDark } = useTheme();
  const [texto, setTexto] = useState(String(cantidad));
  useEffect(() => setTexto(String(cantidad)), [cantidad]);

  // Mientras escribe no se borra la línea aunque el campo quede vacío; recién al salir vale lo que había.
  const escribir = (t: string) => {
    const limpio = t.replace(/\D/g, '').slice(0, 6);
    setTexto(limpio);
    if (Number(limpio) > 0) onChange(Number(limpio));
  };

  const boton = [styles.boton, { backgroundColor: isDark ? '#151C25' : '#EFF6FF', borderColor: isDark ? '#232A34' : '#BFDBFE' }];
  const paso = (n: number) => {
    haptic.light();
    onChange(cantidad + n);
  };
  return (
    <View style={styles.fila}>
      <TouchableOpacity style={boton} onPress={() => paso(-1)} hitSlop={6} accessibilityLabel={`Quitar uno de ${nombre}`}>
        <Ionicons name="remove" size={18} color={theme.primary} />
      </TouchableOpacity>
      <TextInput
        style={[styles.campo, { color: theme.text, borderColor: theme.border }]}
        value={texto}
        onChangeText={escribir}
        onFocus={onFocus}
        onBlur={() => setTexto(String(cantidad))}
        keyboardType="number-pad"
        returnKeyType="done"
        selectTextOnFocus
        accessibilityLabel={`Cantidad de ${nombre}`}
      />
      <TouchableOpacity style={boton} onPress={() => paso(1)} hitSlop={6} accessibilityLabel={`Agregar uno de ${nombre}`}>
        <Ionicons name="add" size={18} color={theme.primary} />
      </TouchableOpacity>
    </View>
  );
}

const styles = StyleSheet.create({
  fila: { flexDirection: 'row', alignItems: 'center', gap: 6 },
  boton: { width: 36, height: 36, borderRadius: 8, borderWidth: 1, alignItems: 'center', justifyContent: 'center' },
  campo: {
    width: 58,
    height: 36,
    borderWidth: 1,
    borderRadius: 8,
    paddingVertical: 0,
    paddingHorizontal: 4,
    textAlign: 'center',
    fontSize: 16,
    fontWeight: '700',
  },
});
