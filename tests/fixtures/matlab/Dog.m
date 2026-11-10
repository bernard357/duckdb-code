classdef Dog < Animal
  % Dog is an Animal that barks.
  methods
    function obj = Dog(n)
      obj@Animal(n);
    end
    function bark(obj)
      obj.speak();
      helper_log(obj.name);
    end
  end
end
