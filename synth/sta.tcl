# OpenSTA script for synth/run.sh: lowRISC's constraints (third_party/ibex/syn: ibex_top.nangate.sdc,
# ibex_top_lr_synth_conf.tcl, tcl/sta_utils.tcl). An output at X% must be stable by X% of the clock; an input
# at X% is stable from X% of the clock. lowRISC calls its budgets "an educated guess", and the path the fusion
# lookahead lengthens starts at the instruction bus, so that bus's budget is swept: SYN_INSTR_IN is a list of
# percentages, the first is the base case (all four path groups), the others re-time the instruction inputs only.
# Prints one line per result: SLACK <group>[@pct] <slack ns> <startpoint> <endpoint>.
set P [expr $::env(SYN_CLK) / 1000.0]
set instr_list $::env(SYN_INSTR_IN)
set instr_in [lindex $instr_list 0]
# a bus port is addressed by its name (all bits); an exact name keeps the *_intg_i ports out, as lowRISC does
proc ports_of {name} { return [get_ports $name] }
read_liberty $::env(SYN_LIB)
read_verilog $::env(SYN_NETLIST)
link_design ibex_top
set_driving_cell [all_inputs] -lib_cell BUF_X2
set_load 10.0 [all_outputs]
create_clock -name clk_i -period $P {clk_i}
set outputs {{instr_req_o 70} {instr_addr_o 70} {data_req_o 70} {data_we_o 70} {data_be_o 70} {data_addr_o 70}
             {data_wdata_o 70} {core_sleep_o 80}}
set inputs [list {test_en_i 0} {hart_id_i 0} {boot_addr_i 0} [list instr_gnt_i $instr_in] [list instr_rvalid_i $instr_in] \
            [list instr_rdata_i $instr_in] [list instr_err_i $instr_in] {data_gnt_i 30} {data_rvalid_i 30} {data_rdata_i 30} \
            {data_err_i 30} {irq_software_i 10} {irq_timer_i 10} {irq_external_i 10} {irq_fast_i 10} {irq_nm_i 10} \
            {debug_req_i 10} {fetch_enable_i 0}]
set in_ports {}; set out_ports {}
foreach o $outputs {
  set ports [ports_of [lindex $o 0]]
  set_output_delay -clock clk_i [expr (1.0 - [lindex $o 1] / 100.0) * $P] $ports
  set out_ports [concat $out_ports $ports]
}
foreach i $inputs {
  set ports [ports_of [lindex $i 0]]
  set_input_delay -clock clk_i [expr [lindex $i 1] / 100.0 * $P] $ports
  set in_ports [concat $in_ports $ports]
}
set flops_in [all_registers -edge_triggered -data_pins]
set flops_out [all_registers -edge_triggered -clock_pins]
group_path -name reg2reg -from $flops_out -to $flops_in
group_path -name reg2out -from $flops_out -to $out_ports
group_path -name in2reg -from $in_ports -to $flops_in
group_path -name in2out -from $in_ports -to $out_ports
foreach g {reg2reg reg2out in2reg in2out} {
  report_checks -path_group $g -group_path_count 1 -digits 3 > "$::env(SYN_OUT)/$g.rpt"
  set paths [find_timing_paths -path_group $g -group_path_count 1]
  if {[llength $paths]} {
    set p [lindex $paths 0]
    puts [format "SLACK %s %.4f %s %s" $g [get_property $p slack] [get_full_name [get_property $p startpoint]] [get_full_name [get_property $p endpoint]]]
  } else { puts "SLACK $g NA - -" }
}
# the path the fusion lookahead lengthens: instruction bus -> compressed decoders -> matcher -> IF/ID register
proc report_from {tag from to rpt} {
  if {$rpt ne ""} { report_checks -from $from -to $to -group_path_count 1 -digits 3 > $rpt }
  set paths [find_timing_paths -from $from -to $to -group_path_count 1]
  if {[llength $paths]} {
    set p [lindex $paths 0]
    puts [format "SLACK %s %.4f %s %s" $tag [get_property $p slack] [get_full_name [get_property $p startpoint]] [get_full_name [get_property $p endpoint]]]
  } else { puts "SLACK $tag NA - -" }
}
set instr_ports [concat [ports_of instr_rdata_i] [ports_of instr_rvalid_i] [ports_of instr_gnt_i] [ports_of instr_err_i]]
report_from instr2reg [ports_of instr_rdata_i] $flops_in "$::env(SYN_OUT)/instr2reg.rpt"
foreach pct [lrange $instr_list 1 end] {
  set_input_delay -clock clk_i [expr $pct / 100.0 * $P] $instr_ports
  report_from "in2reg@$pct" $in_ports $flops_in ""
  report_from "instr2reg@$pct" [ports_of instr_rdata_i] $flops_in "$::env(SYN_OUT)/instr2reg_$pct.rpt"
}

# Shortest clock at which every path group meets lowRISC's constraints (week-7 review: "clock minus slack" is
# exact for reg2reg only, because the I/O budgets are fractions of the period). Bisection on the period with
# the base instruction-bus budget; prints MINPERIOD all <ns> and MINPERIOD reg2reg <ns>.
proc constrain {P pct} {
  global outputs inputs
  create_clock -name clk_i -period $P {clk_i}
  foreach o $outputs { set_output_delay -clock clk_i [expr (1.0 - [lindex $o 1] / 100.0) * $P] [ports_of [lindex $o 0]] }
  foreach i $inputs  {
    set v [lindex $i 1]
    if {[string match instr_* [lindex $i 0]]} { set v $pct }
    set_input_delay -clock clk_i [expr $v / 100.0 * $P] [ports_of [lindex $i 0]]
  }
}
proc worst {groups} {
  set w 1e9
  foreach g $groups {
    set paths [find_timing_paths -path_group $g -group_path_count 1]
    if {[llength $paths]} { set sl [get_property [lindex $paths 0] slack]; if {$sl < $w} { set w $sl } }
  }
  return $w
}
foreach {tag groups} {all {reg2reg reg2out in2reg in2out} reg2reg {reg2reg}} {
  set lo 0.5; set hi 8.0
  while {$hi - $lo > 0.005} {
    set mid [expr ($lo + $hi) / 2.0]
    constrain $mid $instr_in
    if {[worst $groups] >= 0} { set hi $mid } else { set lo $mid }
  }
  puts [format "MINPERIOD %s %.3f" $tag $hi]
}
