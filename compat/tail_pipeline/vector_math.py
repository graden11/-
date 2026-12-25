"""Exact original-910 BF16 rounding without packing to extract parity."""
class VectorMath:
    def __init__(self, instance, tik, tile):
        self.instance, self.elements, self.repeats = instance, tile, tile // 64
        def tensor(dtype, name, size=tile):
            return instance.Tensor(dtype, (size,), name=name, scope=tik.scope_ubuf)
        self.parity = tensor('int32', 'rne_parity')
        self.rounded = tensor('int32', 'rne_words')
        self.scratch = tensor('float32', 'rne_scratch')
        self.nan = tensor('int32', 'rne_nan')
        self.parity_mask = tensor('int32', 'rne_parity_mask')
        self.high_mask = tensor('int32', 'rne_high_mask')
        self.sign_mask = tensor('int32', 'rne_sign_mask')
        self.mantissa_mask = tensor('int32', 'rne_mantissa_mask')
        self.exponent_mask = tensor('int32', 'rne_exponent_mask')
        self.canonical = tensor('int32', 'rne_canonical')
        self.bias = tensor('int32', 'rne_bias')
        self.infinity = tensor('float32', 'rne_inf', 64)
        self.bound = tensor('float32', 'rne_bound', 64)
        self.zeros = tensor('uint16', 'rne_zeros', 512)
        self.temporary = tensor('uint16', 'rne_temporary', 512)
        for tensor_, value in ((self.parity_mask, 65536), (self.high_mask, -65536),
                               (self.sign_mask, -2147483648), (self.mantissa_mask, 8388607),
                               (self.exponent_mask, 2139095040), (self.canonical, 2143289344),
                               (self.bias, 32767)):
            instance.vector_dup(64, tensor_, value, self.repeats, 1, 8)
        instance.vector_dup(64, self.infinity, float('inf'), 1, 1, 8)
        instance.vector_dup(64, self.bound, 3.4028234663852886e38, 1, 1, 8)
        instance.vector_dup(128, self.zeros, 0, 4, 1, 8)

    def logical(self, method, dst, left, right):
        getattr(self.instance, method)(128, dst.reinterpret_cast_to('uint16'),
                               left.reinterpret_cast_to('uint16'), right.reinterpret_cast_to('uint16'),
                               self.elements // 64, 1, 1, 1, 8, 8, 8)

    def rne(self, values):
        instance, repeats = self.instance, self.repeats
        self.logical('vand', self.parity, values, self.parity_mask)
        instance.vconv(64, '', self.scratch, self.parity, repeats, 1, 1, 8, 8)
        instance.vmuls(64, self.scratch, self.scratch, 1.0 / 65536, repeats, 1, 1, 8, 8)
        instance.vconv(64, 'round', self.parity, self.scratch, repeats, 1, 1, 8, 8)
        instance.vadd(64, self.parity, self.parity, self.bias, repeats, 1, 1, 1, 8, 8, 8)
        instance.vadd(64, self.rounded, values.reinterpret_cast_to('int32'), self.parity,
               repeats, 1, 1, 1, 8, 8, 8)

    def native(self, values):
        instance, repeats = self.instance, self.repeats
        self.rne(values)
        self.logical('vand', self.rounded, self.rounded, self.high_mask)
        self.logical('vand', self.nan, values, self.sign_mask)
        self.logical('vor', self.nan, self.nan, self.canonical)
        self.logical('vand', self.parity, values, self.mantissa_mask)
        instance.vconv(64, '', self.scratch, self.parity, repeats, 1, 1, 8, 8)
        self.logical('vand', self.parity, values, self.exponent_mask)
        for section in range(repeats):
            offset = section * 64
            payload = instance.vcmp_gt(64, self.scratch[offset], self.zeros.reinterpret_cast_to('float32'), 1, 1)
            instance.vsel(64, 0, self.nan.reinterpret_cast_to('float32')[offset], payload,
                   self.nan.reinterpret_cast_to('float32')[offset], self.rounded.reinterpret_cast_to('float32')[offset],
                   1, 1, 1, 1, 8, 8, 8)
            special = instance.vcmp_eq(64, self.parity.reinterpret_cast_to('float32')[offset], self.infinity, 1, 1)
            instance.vsel(64, 0, values[offset], special, self.nan.reinterpret_cast_to('float32')[offset],
                   self.rounded.reinterpret_cast_to('float32')[offset], 1, 1, 1, 1, 8, 8, 8)

    def expand(self, source, destination, destination_offset=0):
        instance = self.instance
        halves = destination.reinterpret_cast_to('uint16')
        for chunk in range(self.elements // 256):
            instance.vnchwconv(False, False, [self.temporary[32 * j] for j in range(16)],
                        [source[chunk * 256 + 16 * j] for j in range(16)], 1, 0, 0)
            instance.vnchwconv(False, False, [halves[destination_offset * 2 + chunk * 512 + 32 * j] for j in range(16)],
                        [self.zeros[0] if j % 2 == 0 else self.temporary[32 * (j // 2)] for j in range(16)],
                        2, 1, 16)

    def pack(self, words, output):
        instance = self.instance
        halves = words.reinterpret_cast_to('uint16')
        for chunk in range(self.elements // 256):
            instance.vnchwconv(False, False, [self.temporary[32 * j] for j in range(16)],
                        [halves[chunk * 512 + 32 * j] for j in range(16)], 2, 1, 1)
            instance.vnchwconv(False, False, [output[chunk * 256 + 16 * j] for j in range(16)],
                        [self.temporary[32 * (2 * (j % 8) + 1) + 16 * (j // 8)] for j in range(16)],
                        1, 0, 0)

    def model_output(self, values, output):
        instance, repeats = self.instance, self.repeats
        self.rne(values)
        instance.vabs(64, self.scratch, values, repeats, 1, 1, 8, 8)
        for section in range(repeats):
            offset = section * 64
            finite = instance.vcmp_le(64, self.scratch[offset], self.bound, 1, 1)
            instance.vsel(64, 0, self.rounded.reinterpret_cast_to('float32')[offset], finite,
                   self.rounded.reinterpret_cast_to('float32')[offset], values[offset],
                   1, 1, 1, 1, 8, 8, 8)
        self.pack(self.rounded, output)
