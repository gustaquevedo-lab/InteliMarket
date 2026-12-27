// components/pedido/ProductCard.tsx
import React from 'react';
import { View, Text, StyleSheet, TouchableOpacity } from 'react-native';
import { Ionicons } from '@expo/vector-icons';
import { Card } from '@/components/ui/Card';
import { Badge } from '@/components/ui/Badge';
import { formatGS } from '@/lib/format';
import { useTheme } from '@/hooks/useTheme';
import { haptic } from '@/lib/haptics';
import { precioEn } from '@/lib/precios';
import { ProductoCliente } from '@/hooks/useCatalogo';
import { Cantidad } from './Cantidad';

interface ProductCardProps {
  product: ProductoCliente;
  quantityInCart: number;
  onCantidad: (cantidad: number) => void;
  onEscribir?: () => void;
}

export function ProductCard({
  product,
  quantityInCart,
  onCantidad,
  onEscribir,
}: ProductCardProps) {
  const { theme, isDark } = useTheme();
  const stock = product.stock ?? 0;
  const isOutOfStock = stock <= 0;
  const isCriticalStock = stock > 0 && stock <= 5;
  const hasStock = stock > 0;
  const precio = precioEn(product.escala, Math.max(1, quantityInCart));
  // Próxima escala que todavía no alcanzó, para que el vendedor pueda ofrecerla.
  const proxima = product.escala.find(([desde]) => desde > Math.max(1, quantityInCart));

  const handleAdd = () => {
    haptic.medium();
    onCantidad(1);
  };

  return (
    <Card
      style={[
        styles.card,
        {
          backgroundColor: isDark
            ? (quantityInCart > 0 ? '#1E293B' : '#0F172A')
            : (quantityInCart > 0 ? '#F0FDF4' : '#FFFFFF'),
          borderColor: quantityInCart > 0 ? theme.primary : isDark ? '#334155' : theme.border,
          borderWidth: quantityInCart > 0 ? 1.5 : 1,
        },
      ]}
    >
      <View style={styles.header}>
        <View style={styles.info}>
          {product.linea_nombre && (
            <Badge label={product.linea_nombre} variant="neutral" style={styles.badge} />
          )}
          <Text
            style={[styles.title, { color: theme.text }]}
            numberOfLines={2}
          >
            {product.nombre}
          </Text>
          {product.sku && (
            <Text style={[styles.sku, { color: theme.textMuted }]}>
              SKU: {product.sku}
            </Text>
          )}
        </View>

        <View style={styles.priceContainer}>
          <Text style={[styles.price, { color: theme.primary }]}>
            {formatGS(precio)}
          </Text>
          {proxima && (
            <Text style={[styles.sku, { color: theme.textSecondary }]}>
              Desde {proxima[0]}: {formatGS(proxima[1])}
            </Text>
          )}
          <View
            style={[
              styles.stockBadge,
              {
                backgroundColor: isOutOfStock
                  ? (isDark ? '#450A0A' : '#FEE2E2')
                  : isCriticalStock
                  ? (isDark ? '#78350F' : '#FEF3C7')
                  : (isDark ? '#064E3B' : '#D1FAE5'),
              },
            ]}
          >
            <Text
              style={[
                styles.stockBadgeText,
                {
                  color: isOutOfStock
                    ? '#EF4444'
                    : isCriticalStock
                    ? '#F59E0B'
                    : '#10B981',
                },
              ]}
            >
              {isOutOfStock
                ? 'Sin stock'
                : isCriticalStock
                ? `Crítico: ${Math.round(stock)}`
                : `Stock: ${Math.round(stock)} ${product.unidad_medida || 'un.'}`}
            </Text>
          </View>
        </View>
      </View>

      <View
        style={[
          styles.footer,
          { borderTopColor: isDark ? '#232A34' : theme.borderLight },
        ]}
      >
        {quantityInCart === 0 ? (
          <TouchableOpacity
            style={[
              styles.addButton,
              { backgroundColor: hasStock ? theme.primary : isDark ? '#1F2937' : theme.border },
            ]}
            onPress={handleAdd}
            disabled={!hasStock}
            activeOpacity={0.7}
          >
            <Ionicons
              name="cart-outline"
              size={16}
              color={isDark ? '#002109' : '#FFFFFF'}
              style={{ marginRight: 6 }}
            />
            <Text
              style={[
                styles.addButtonText,
                { color: isDark ? '#002109' : '#FFFFFF' },
              ]}
            >
              Agregar
            </Text>
          </TouchableOpacity>
        ) : (
          <View style={styles.stepperContainer}>
            <Cantidad nombre={product.nombre} cantidad={quantityInCart} onChange={onCantidad} onFocus={onEscribir} />

            <Text style={[styles.subtotalText, { color: theme.textSecondary }]}>
              Subtotal: <Text style={{ fontWeight: '700', color: theme.text }}>{formatGS(precio * quantityInCart)}</Text>
            </Text>
          </View>
        )}
      </View>
    </Card>
  );
}

const styles = StyleSheet.create({
  card: {
    padding: 14,
    marginBottom: 10,
  },
  header: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    alignItems: 'flex-start',
  },
  info: {
    flex: 1,
    paddingRight: 12,
  },
  badge: {
    marginBottom: 4,
  },
  title: {
    fontSize: 16,
    fontWeight: '600',
    lineHeight: 20,
  },
  sku: {
    fontSize: 13,
    marginTop: 2,
  },
  priceContainer: {
    alignItems: 'flex-end',
  },
  price: {
    fontSize: 16,
    fontWeight: '700',
  },
  stock: {
    fontSize: 12,
    fontWeight: '600',
    marginTop: 2,
  },
  footer: {
    marginTop: 12,
    paddingTop: 10,
    borderTopWidth: 1,
    flexDirection: 'row',
    justifyContent: 'flex-end',
  },
  addButton: {
    flexDirection: 'row',
    alignItems: 'center',
    paddingVertical: 7,
    paddingHorizontal: 16,
    borderRadius: 8,
  },
  addButtonText: {
    fontSize: 14,
    fontWeight: '600',
  },
  stepperContainer: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    width: '100%',
  },
  stepBtn: {
    width: 32,
    height: 32,
    borderRadius: 8,
    justifyContent: 'center',
    alignItems: 'center',
    borderWidth: 1,
  },
  qtyContainer: {
    minWidth: 36,
    alignItems: 'center',
  },
  qtyText: {
    fontSize: 16,
    fontWeight: '700',
  },
  subtotalText: {
    fontSize: 14,
    marginLeft: 'auto',
  },
  stockBadge: {
    paddingHorizontal: 7,
    paddingVertical: 3,
    borderRadius: 6,
    marginTop: 4,
    alignSelf: 'flex-end',
  },
  stockBadgeText: {
    fontSize: 12,
    fontWeight: '700',
  },
});

