idf_component_register(SRCS "gh_ctrl.c" "gh_check.c" "gh_modbus.c" "gh_msg.c" INCLUDE_DIRS "include")
target_compile_options(${COMPONENT_LIB} PRIVATE -Wall -Wextra -Wdouble-promotion)
