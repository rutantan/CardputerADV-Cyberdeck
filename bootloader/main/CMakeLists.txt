# CyberDeck bootloader main (replaces ESP-IDF's bootloader main), see bootloader_start.c
idf_component_register(SRCS "bootloader_start.c"
                    REQUIRES bootloader bootloader_support spi_flash)

# Use the default linker scripts
idf_build_get_property(scripts BOOTLOADER_LINKER_SCRIPT)
target_linker_script(${COMPONENT_LIB} INTERFACE "${scripts}")

# Like ESP-IDF's stock bootloader main: pull in UIFlow's bootloader_components/boot_hooks
# (its hooks are weak symbols, so they would not be linked without this)
target_link_libraries(${COMPONENT_LIB} INTERFACE "-u bootloader_hooks_include")
